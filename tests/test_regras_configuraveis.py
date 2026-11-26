"""Etapa D: regras de resultado configuráveis (motor puro, modelo e serviços)."""

from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404

from apps.auditoria.models import RegistroAuditoria
from apps.avaliacao import regras
from apps.avaliacao.configuracao import (
    atualizar_configuracao,
    criar_modelo,
    definir_regra,
    nova_versao,
    parametros_da_grade,
    publicar_modelo,
)
from apps.avaliacao.models import RegraResultado
from apps.avaliacao.regras import Formula, ModoRecuperacao, Parametros, SituacaoAno
from apps.avaliacao.regras import Resultado as R
from apps.avaliacao.services import (
    calcular_resultado,
    decidir_conselho,
    lancar_nota,
    lancar_recuperacao,
    resultado_do_ano_da_matricula,
)
from apps.frequencia.services import registrar_frequencia
from apps.matriculas.services import encerrar_matricula
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db


def P(**kw):  # noqa: N802
    return Parametros(**kw)


# --- Motor puro: médias ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("formula", "pesos", "notas", "esperado"),
    [
        (Formula.SIMPLES, (), [6, 8, None], D("7.00")),
        (Formula.MAIOR, (), [6, 9, 4], D("9.00")),
        (Formula.MAIOR, (), [None, None], None),
        (Formula.PONDERADA, (1, 2, 3), [(1, 4), (2, 6), (3, 8)], D("6.67")),
        (Formula.PONDERADA, (1, 2, 3), [(1, 4), (3, 8)], D("7.00")),  # período 2 sem nota
        (Formula.PONDERADA, (1, 1), [(2, 9)], D("9.00")),
        (Formula.SIMPLES, (), [], None),
    ],
)
def test_medias(formula, pesos, notas, esperado):
    assert regras.media_periodos(notas, formula, pesos) == esperado


def test_ponderada_sem_peso_para_o_periodo_e_formula_desconhecida():
    with pytest.raises(ValueError, match="pesos"):
        regras.media_periodos([(3, 5)], Formula.PONDERADA, (1, 2))
    with pytest.raises(ValueError, match="pesos"):
        regras.media_periodos([(0, 5)], Formula.PONDERADA, (1, 2))
    with pytest.raises(ValueError, match="Fórmula"):
        regras.media_periodos([5], "soma")


def test_arredondamento_comercial_nas_medias():
    assert regras.media_periodos([D("6.665"), D("6.665")]) == D("6.67")


# --- Motor puro: recuperação ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("modo", "media", "rec", "esperado"),
    [
        (ModoRecuperacao.SUBSTITUI_SE_MAIOR, D("4"), D("7"), D("7.00")),
        (ModoRecuperacao.SUBSTITUI_SE_MAIOR, D("4"), D("3"), D("4")),
        (ModoRecuperacao.MEDIA_DAS_DUAS, D("4"), D("7"), D("5.50")),
        (ModoRecuperacao.MEDIA_DAS_DUAS, D("4"), D("3"), D("3.50")),  # pode baixar: é a regra
        (ModoRecuperacao.NENHUMA, D("4"), D("9"), D("4")),
        (ModoRecuperacao.MEDIA_DAS_DUAS, None, D("6"), D("6.00")),
        (ModoRecuperacao.SUBSTITUI_SE_MAIOR, D("4"), None, D("4")),
    ],
)
def test_modos_de_recuperacao(modo, media, rec, esperado):
    assert regras.media_apos_recuperacao(media, rec, modo) == esperado


# --- Motor puro: resultado da disciplina --------------------------------------------------------


def calc(notas, rec=None, conselho=False, faltas=0, carga=None, **kw):
    return regras.avaliar_disciplina(notas, rec, conselho, faltas, carga, P(**kw))


def test_media_minima_configuravel():
    assert calc([6, 6]).resultado == R.APROVADO
    assert calc([6, 6], media_minima=D("7")).resultado == R.ABAIXO_DA_MEDIA
    assert calc([7, 7], media_minima=D("7")).resultado == R.APROVADO  # no limite


def test_recuperacao_media_das_duas_pode_nao_aprovar():
    c = calc([4], rec=D("7"), recuperacao=ModoRecuperacao.MEDIA_DAS_DUAS)
    assert (c.media_final, c.resultado) == (D("5.50"), R.APROVADO_RECUPERACAO)
    c = calc([3], rec=D("7"), recuperacao=ModoRecuperacao.MEDIA_DAS_DUAS)
    assert (c.media_final, c.resultado) == (D("5.00"), R.APROVADO_RECUPERACAO)
    c = calc([3], rec=D("6"), recuperacao=ModoRecuperacao.MEDIA_DAS_DUAS)
    assert (c.media_final, c.resultado) == (D("4.50"), R.REPROVADO_RECUPERACAO)


def test_sem_recuperacao_na_regra_ignora_a_nota_de_recuperacao():
    c = calc([4], rec=D("9"), recuperacao=ModoRecuperacao.NENHUMA)
    assert (c.media_final, c.resultado) == (D("4.00"), R.ABAIXO_DA_MEDIA)
    assert calc([], rec=D("9"), recuperacao=ModoRecuperacao.NENHUMA).resultado == R.SEM_NOTAS


def test_conselho_so_vale_se_a_regra_permitir():
    assert calc([4], conselho=True).resultado == R.APROVADO_CONSELHO
    c = calc([4], conselho=True, conselho_permitido=False)
    assert c.resultado == R.ABAIXO_DA_MEDIA
    assert c.media_final == D("4.00")  # conselho nunca altera a média


def test_percentual_de_faltas_configuravel():
    assert calc([9], faltas=2, carga=8).resultado == R.REPROVADO_FALTAS  # 25%
    assert calc([9], faltas=2, carga=8, percentual_faltas=D("30")).resultado == R.APROVADO
    assert calc([9], faltas=3, carga=8, percentual_faltas=D("30")).resultado == R.REPROVADO_FALTAS
    assert calc([9], faltas=7, carga=None).resultado == R.APROVADO  # sem carga não há regra


def test_faltas_prevalecem_e_mantem_a_media():
    c = calc([9], rec=D("10"), conselho=True, faltas=2, carga=8)
    assert c.resultado == R.REPROVADO_FALTAS and c.media_final == D("10.00")


def test_ponderada_no_resultado():
    c = calc([(1, 2), (2, 9)], formula=Formula.PONDERADA, pesos=(1, 3))
    assert c.media_periodos == D("7.25") and c.resultado == R.APROVADO


def test_explicacao_lista_os_passos_em_ordem():
    c = calc([4, 4], rec=D("7"))
    assert [p["passo"] for p in c.passos] == ["media_periodos", "recuperacao"]
    assert c.passos[0] == {"passo": "media_periodos", "formula": "simples", "media": "4.00"}
    assert c.passos[1]["media_final"] == "7.00"
    c = calc([9])
    assert [p["passo"] for p in c.passos] == ["media_periodos", "media_minima"]
    assert c.passos[1]["aprovado"] is True
    assert [p["passo"] for p in calc([9], faltas=2, carga=8).passos] == ["media_periodos", "faltas"]
    assert [p["passo"] for p in calc([]).passos] == ["media_periodos", "sem_notas"]
    c = calc([4], conselho=True)
    assert [p["passo"] for p in c.passos] == ["media_periodos", "conselho"]
    c = calc([4])
    assert c.passos[-1] == {"passo": "media_minima", "minima": "5.00", "aprovado": False}


def test_padrao_equivale_ao_comportamento_confirmado():
    a = regras.avaliar_disciplina([4, 4], D("6"), False, 0, None)
    assert (a.media_final, a.resultado) == regras.resultado_disciplina([4, 4], D("6"))
    assert regras.PADRAO == Parametros()


# --- Motor puro: resultado do ano ---------------------------------------------------------------


def ano(res, dep=False, maximo=0):
    return regras.resultado_do_ano(res, dep, maximo)[0]


def test_ano_aprovado_conselho_incompleto():
    ok = (R.APROVADO, True)
    assert ano([ok, (R.APROVADO_RECUPERACAO, True)]) == SituacaoAno.APROVADO
    assert ano([ok, (R.APROVADO_CONSELHO, True)]) == SituacaoAno.APROVADO_CONSELHO
    assert ano([]) == SituacaoAno.INCOMPLETO
    assert ano([ok, (R.SEM_NOTAS, True)]) == SituacaoAno.INCOMPLETO
    assert ano([(R.SEM_NOTAS, True), (R.ABAIXO_DA_MEDIA, True)], True, 5) == SituacaoAno.INCOMPLETO


def test_ano_reprovado_quando_dependencia_desligada():
    assert ano([(R.APROVADO, True), (R.ABAIXO_DA_MEDIA, True)]) == SituacaoAno.REPROVADO


@pytest.mark.parametrize(
    ("reprovadas", "maximo", "esperado"),
    [
        (1, 1, SituacaoAno.APROVADO_DEPENDENCIA),
        (2, 2, SituacaoAno.APROVADO_DEPENDENCIA),
        (2, 1, SituacaoAno.REPROVADO),
        (1, 0, SituacaoAno.REPROVADO),
    ],
)
def test_ano_dependencia_respeita_o_maximo(reprovadas, maximo, esperado):
    res = [(R.APROVADO, True)] + [(R.REPROVADO_RECUPERACAO, True)] * reprovadas
    assert ano(res, True, maximo) == esperado


def test_ano_dependencia_nao_vale_para_faltas_nem_disciplina_que_nao_admite():
    assert ano([(R.REPROVADO_FALTAS, True)], True, 3) == SituacaoAno.REPROVADO
    assert ano([(R.ABAIXO_DA_MEDIA, False)], True, 3) == SituacaoAno.REPROVADO
    assert ano([(R.ABAIXO_DA_MEDIA, True), (R.ABAIXO_DA_MEDIA, False)], True, 3) == (
        SituacaoAno.REPROVADO
    )


def test_ano_explicacao_traz_a_decisao_de_dependencia():
    _, passos = regras.resultado_do_ano([(R.ABAIXO_DA_MEDIA, True)], True, 2)
    assert passos[-1] == {"passo": "dependencia", "habilitada": True, "maximo": 2, "aplicada": True}


# --- Modelo e serviços --------------------------------------------------------------------------


@pytest.fixture
def rg(_av):  # noqa: F811
    r = SimpleNamespace(**vars(_av))
    r.novo = lambda regra=None, **kw: criar_modelo(  # noqa: E731
        r.u.admin_a, r.ano.pk, nome="Regra", modalidade="parecer", regra=regra, **kw
    )
    return r


def pub(rg, regra=None, **kw):
    return publicar_modelo(rg.u.admin_a, rg.novo(regra, **kw).pk)


def test_sem_modelo_vale_o_padrao_confirmado(rg):
    assert parametros_da_grade(rg.g_mat) == Parametros()
    lancar_nota(rg.u.prof_a1, rg.g_mat.pk, rg.m_joao.pk, rg.p1.pk, 4)
    lancar_recuperacao(rg.u.prof_a1, rg.g_mat.pk, rg.m_joao.pk, 7)
    r = calcular_resultado(rg.m_joao, rg.g_mat)
    assert (r["media_final"], r["resultado"]) == (D("7.00"), R.APROVADO_RECUPERACAO)
    assert [p["passo"] for p in r["explicacao"]] == ["media_periodos", "recuperacao"]


def test_publicar_sem_regra_cria_o_padrao_explicito(rg):
    m = pub(rg)
    r = RegraResultado.objects.get(modelo=m)
    assert (r.formula, r.media_minima, r.percentual_faltas) == ("simples", D("5.00"), D("25.00"))
    assert parametros_da_grade(rg.g_mat) == Parametros()


def test_regra_do_modelo_muda_o_resultado(rg):
    pub(rg, {"media_minima": "7", "recuperacao": "media_das_duas"})
    lancar_nota(rg.u.prof_a1, rg.g_mat.pk, rg.m_joao.pk, rg.p1.pk, 6)
    assert calcular_resultado(rg.m_joao, rg.g_mat)["resultado"] == R.ABAIXO_DA_MEDIA
    lancar_recuperacao(rg.u.prof_a1, rg.g_mat.pk, rg.m_joao.pk, 9)
    r = calcular_resultado(rg.m_joao, rg.g_mat)
    assert (r["media_final"], r["resultado"]) == (D("7.50"), R.APROVADO_RECUPERACAO)


def test_ponderada_usa_a_ordem_dos_periodos(rg):
    pub(rg, {"formula": "ponderada", "pesos": [1, 3]})  # o ano tem 2 períodos
    lancar_nota(rg.u.prof_a1, rg.g_mat.pk, rg.m_joao.pk, rg.p1.pk, 2)
    lancar_nota(rg.u.prof_a1, rg.g_mat.pk, rg.m_joao.pk, rg.p2.pk, 9)
    assert calcular_resultado(rg.m_joao, rg.g_mat)["media_final"] == D("7.25")


def test_ponderada_exige_um_peso_por_periodo(rg):
    m = rg.novo({"formula": "ponderada", "pesos": [1, 2, 3]})
    with pytest.raises(ValidationError, match="peso por período"):
        publicar_modelo(rg.u.admin_a, m.pk)
    assert m.estado == "rascunho"


@pytest.mark.parametrize(
    "regra",
    [
        "x",
        {"outro": 1},
        {"formula": "soma"},
        {"formula": "ponderada"},
        {"formula": "ponderada", "pesos": []},
        {"formula": "ponderada", "pesos": [0, 1]},
        {"formula": "ponderada", "pesos": [101]},
        {"formula": "ponderada", "pesos": [True]},
        {"formula": "ponderada", "pesos": [1.5]},
        {"formula": "ponderada", "pesos": [1] * 13},
        {"pesos": [1, 2]},  # pesos sem ponderada
        {"recuperacao": "dobro"},
        {"media_minima": "0"},
        {"media_minima": "10.01"},
        {"media_minima": "abc"},
        {"media_minima": True},
        {"media_minima": "NaN"},
        {"percentual_faltas": "0"},
        {"percentual_faltas": "100.01"},
        {"percentual_faltas": "-5"},
        {"conselho_permitido": "sim"},
        {"permite_dependencia": 1},
    ],
)
def test_regra_invalida_nao_cria_nada(rg, regra):
    with pytest.raises(ValidationError):
        rg.novo(regra)
    assert not RegraResultado.objects.exists()


def test_definir_regra_so_no_rascunho_e_audita(rg):
    m = rg.novo()
    definir_regra(rg.u.admin_a, m.pk, media_minima="6", conselho_permitido=False)
    assert RegraResultado.objects.get(modelo=m).media_minima == D("6.00")
    definir_regra(rg.u.admin_a, m.pk, formula="maior")  # redefine por inteiro
    r = RegraResultado.objects.get(modelo=m)
    assert (r.formula, r.media_minima, r.conselho_permitido) == ("maior", D("5.00"), True)
    log = RegistroAuditoria.objects.filter(acao="avaliacao.modelo_regra_definida").order_by("id")
    assert log.count() == 2 and log[1].antes["regra"]["media_minima"] == "6.00"
    with pytest.raises(ValidationError):
        definir_regra(rg.u.admin_a, m.pk, formula="soma")
    assert RegraResultado.objects.get(modelo=m).formula == "maior"  # inválida não apaga a atual
    publicar_modelo(rg.u.admin_a, m.pk)
    with pytest.raises(ValidationError):
        definir_regra(rg.u.admin_a, m.pk, formula="simples")


def test_regra_publicada_e_imutavel_em_todas_as_portas(rg):
    m = pub(rg, {"media_minima": "6"})
    r = RegraResultado.objects.get(modelo=m)
    r.media_minima = 1
    with pytest.raises(ValidationError):
        r.save()
    with pytest.raises(ValidationError):
        r.delete()
    assert RegraResultado.objects.get(modelo=m).media_minima == D("6.00")


def test_nova_versao_copia_a_regra_e_a_antiga_nao_muda(rg):
    v1 = pub(rg, {"media_minima": "6", "recuperacao": "nenhuma"})
    v2 = nova_versao(rg.u.admin_a, v1.pk)
    r2 = RegraResultado.objects.get(modelo=v2)
    assert (r2.media_minima, r2.recuperacao) == (D("6.00"), "nenhuma")
    definir_regra(rg.u.admin_a, v2.pk, media_minima="8")
    publicar_modelo(rg.u.admin_a, v2.pk)
    assert RegraResultado.objects.get(modelo=v1).media_minima == D("6.00")
    assert parametros_da_grade(rg.g_mat).media_minima == D("8.00")


def test_so_admin_da_rede_define_regra_e_gestor_so_com_a_chave(rg):
    m = rg.novo()
    for quem in (rg.u.gestor_a1, rg.u.prof_a1, rg.sec_a1):
        with pytest.raises(PermissionDenied):
            definir_regra(quem, m.pk, media_minima="6")
    me = criar_modelo(rg.u.admin_a, rg.ano.pk, nome="E", modalidade="parecer", escola_id=rg.a1.pk)
    with pytest.raises(PermissionDenied):
        definir_regra(rg.u.gestor_a1, me.pk, media_minima="6")
    atualizar_configuracao(rg.u.admin_a, rg.rede_a.pk, escola_pode_personalizar=True)
    definir_regra(rg.u.gestor_a1, me.pk, media_minima="6")
    with pytest.raises(Http404):
        definir_regra(rg.u.gestor_b1, me.pk, media_minima="6")


def test_banco_recusa_regra_incoerente(rg):
    m = rg.novo()
    for campos in (
        {"media_minima": 0},
        {"media_minima": 11},
        {"percentual_faltas": 0},
        {"percentual_faltas": 101},
        {"formula": "soma"},
        {"recuperacao": "dobro"},
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            RegraResultado.objects.create(modelo=m, **campos)


# --- Conselho, faltas e ano com a regra --------------------------------------------------------


def test_conselho_recusado_quando_a_regra_nao_permite(rg):
    pub(rg, {"conselho_permitido": False})
    lancar_nota(rg.u.prof_a1, rg.g_mat.pk, rg.m_joao.pk, rg.p1.pk, 4)
    with pytest.raises(ValidationError, match="conselho"):
        decidir_conselho(rg.u.gestor_a1, rg.g_mat.pk, rg.m_joao.pk, "justificativa suficiente")


def test_conselho_funciona_com_a_regra_padrao(rg):
    pub(rg)
    lancar_nota(rg.u.prof_a1, rg.g_mat.pk, rg.m_joao.pk, rg.p1.pk, 4)
    decidir_conselho(rg.u.gestor_a1, rg.g_mat.pk, rg.m_joao.pk, "justificativa suficiente")
    r = calcular_resultado(rg.m_joao, rg.g_mat)
    assert (r["media_final"], r["resultado"]) == (D("4.00"), R.APROVADO_CONSELHO)


def test_percentual_de_faltas_da_regra_vale_na_frequencia_real(rg):
    pub(rg, {"percentual_faltas": "50"})
    rg.g_mat.carga_horaria_anual = 8
    rg.g_mat.save()
    lancar_nota(rg.u.prof_a1, rg.g_mat.pk, rg.m_joao.pk, rg.p1.pk, 9)
    for d in (2, 3):
        registrar_frequencia(rg.u.prof_a1, rg.g_mat.pk, date(2026, 3, d), {rg.m_joao.pk: "falta"})
    assert calcular_resultado(rg.m_joao, rg.g_mat)["resultado"] == R.APROVADO  # 25% < 50%
    for d in (4, 5):
        registrar_frequencia(rg.u.prof_a1, rg.g_mat.pk, date(2026, 3, d), {rg.m_joao.pk: "falta"})
    assert calcular_resultado(rg.m_joao, rg.g_mat)["resultado"] == R.REPROVADO_FALTAS


def lancar_ano(rg, mat, por):
    lancar_nota(rg.u.prof_a1, rg.g_mat.pk, rg.m_joao.pk, rg.p1.pk, mat)
    rg.g_por.professor = rg.u.prof_a1
    rg.g_por.save()
    lancar_nota(rg.u.prof_a1, rg.g_por.pk, rg.m_joao.pk, rg.p1.pk, por)


def test_ano_aprovado_e_reprovado_com_a_configuracao_padrao(rg):
    lancar_ano(rg, 8, 7)
    r = resultado_do_ano_da_matricula(rg.m_joao)
    assert r["situacao"] == SituacaoAno.APROVADO and set(r["disciplinas"]) == {
        "Matemática",
        "Português",
    }
    lancar_nota(rg.u.prof_a1, rg.g_por.pk, rg.m_joao.pk, rg.p1.pk, 3)
    assert resultado_do_ano_da_matricula(rg.m_joao)["situacao"] == SituacaoAno.REPROVADO


def test_ano_incompleto_enquanto_falta_nota(rg):
    lancar_nota(rg.u.prof_a1, rg.g_mat.pk, rg.m_joao.pk, rg.p1.pk, 8)
    assert resultado_do_ano_da_matricula(rg.m_joao)["situacao"] == SituacaoAno.INCOMPLETO


def test_dependencia_pela_configuracao_da_rede(rg):
    lancar_ano(rg, 8, 3)
    atualizar_configuracao(
        rg.u.admin_a, rg.rede_a.pk, dependencia_habilitada=True, dependencia_max_disciplinas=1
    )
    r = resultado_do_ano_da_matricula(rg.m_joao)
    assert r["situacao"] == SituacaoAno.APROVADO_DEPENDENCIA
    assert r["explicacao"][-1]["aplicada"] is True
    lancar_nota(rg.u.prof_a1, rg.g_mat.pk, rg.m_joao.pk, rg.p1.pk, 2)  # agora 2 reprovadas
    assert resultado_do_ano_da_matricula(rg.m_joao)["situacao"] == SituacaoAno.REPROVADO
    atualizar_configuracao(rg.u.admin_a, rg.rede_a.pk, dependencia_max_disciplinas=2)
    assert resultado_do_ano_da_matricula(rg.m_joao)["situacao"] == SituacaoAno.APROVADO_DEPENDENCIA


def test_dependencia_da_rede_a_nao_vale_na_rede_b(rg):
    lancar_ano(rg, 8, 3)
    atualizar_configuracao(
        rg.u.admin_a, rg.rede_a.pk, dependencia_habilitada=True, dependencia_max_disciplinas=1
    )
    from apps.avaliacao.configuracao import configuracao_da_rede

    assert not configuracao_da_rede(rg.rede_b.pk).dependencia_habilitada


def test_disciplina_marcada_sem_dependencia_reprova_o_ano(rg):
    por = criar_modelo(
        rg.u.admin_a,
        rg.ano.pk,
        nome="Port",
        modalidade="parecer",
        disciplina_id=rg.por.pk,
        regra={"permite_dependencia": False},
    )
    publicar_modelo(rg.u.admin_a, por.pk)
    lancar_ano(rg, 8, 3)
    atualizar_configuracao(
        rg.u.admin_a, rg.rede_a.pk, dependencia_habilitada=True, dependencia_max_disciplinas=3
    )
    assert resultado_do_ano_da_matricula(rg.m_joao)["situacao"] == SituacaoAno.REPROVADO


def test_conselho_em_todas_as_reprovadas_aprova_o_ano_pelo_conselho(rg):
    lancar_ano(rg, 8, 3)
    decidir_conselho(rg.u.gestor_a1, rg.g_por.pk, rg.m_joao.pk, "justificativa suficiente")
    assert resultado_do_ano_da_matricula(rg.m_joao)["situacao"] == SituacaoAno.APROVADO_CONSELHO


def test_matricula_transferida_e_outras_situacoes(rg):
    lancar_ano(rg, 8, 7)
    encerrar_matricula(rg.sec_a1, rg.m_maria.pk, "cancelada", "desistiu da vaga")
    rg.m_maria.refresh_from_db()
    assert resultado_do_ano_da_matricula(rg.m_maria)["situacao"] is None
    encerrar_matricula(rg.sec_a1, rg.m_joao.pk, "transferida", "mudou de cidade")
    rg.m_joao.refresh_from_db()
    assert resultado_do_ano_da_matricula(rg.m_joao)["situacao"] == "transferido"


def test_media_minima_da_regra_vale_tambem_na_aprovacao_por_recuperacao():
    c = calc([2], rec=D("4"), media_minima=D("3"))
    assert (c.media_final, c.resultado) == (D("4.00"), R.APROVADO_RECUPERACAO)
    c = calc([2], rec=D("6"), media_minima=D("7"))
    assert c.resultado == R.REPROVADO_RECUPERACAO


def test_limite_gravado_nao_vale_com_a_dependencia_desligada(rg):
    from apps.avaliacao.models import ConfiguracaoAvaliacao

    ConfiguracaoAvaliacao.objects.create(
        rede=rg.rede_a, dependencia_habilitada=False, dependencia_max_disciplinas=3
    )
    lancar_ano(rg, 8, 3)
    assert resultado_do_ano_da_matricula(rg.m_joao)["situacao"] == SituacaoAno.REPROVADO

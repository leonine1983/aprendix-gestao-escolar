"""Etapa F: parecer descritivo, desenvolvimento (Educação Infantil), conceitos e habilidades."""

import threading
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection, transaction
from django.http import Http404
from django.utils import timezone

from apps.auditoria.models import RegistroAuditoria
from apps.avaliacao.configuracao import (
    atualizar_configuracao,
    criar_escala,
    criar_modelo,
    modelo_da_turma,
    publicar_modelo,
)
from apps.avaliacao.fechamento import (
    fechar_ano,
    fechar_periodo,
    pendencias_do_periodo,
    pendencias_em_lote,
    reabrir_ano,
    resultado_final,
)
from apps.avaliacao.models import (
    ConceitoLancado,
    ParecerDescritivo,
    RegistroDesenvolvimento,
)
from apps.avaliacao.registros import (
    lancar_conceito,
    registrar_desenvolvimento,
    registrar_parecer,
    registros_da_matricula,
)
from apps.estrutura_academica.models import Etapa
from apps.identidade.models import Usuario
from apps.instituicoes.models import Papel, Vinculo
from apps.matriculas.services import encerrar_matricula
from tests.helpers import verificar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db

NIVEIS = [
    {"sigla": "D", "descricao": "Desenvolvido"},
    {"sigla": "E", "descricao": "Em desenvolvimento"},
    {"sigla": "N", "descricao": "Ainda não"},
]
CAMPO = "eu_outro_nos"
TXT = "A criança participa das rodas de conversa e partilha materiais com os colegas."


@pytest.fixture
def ef(_av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    x.g_por.professor = x.u.prof_a1
    x.g_por.save()
    return x


def modelo_parecer(ef, **kw):
    m = criar_modelo(
        ef.u.admin_a, ef.ano.pk, nome="Infantil", modalidade="parecer", etapa_id=ef.etapa.pk, **kw
    )
    return publicar_modelo(ef.u.admin_a, m.pk)


def conceitos(ef, modalidade="conceito", disciplina=None):
    escala = criar_escala(
        ef.u.admin_a,
        ef.rede_a.pk,
        f"Esc {modalidade}",
        "conceito" if modalidade == "conceito" else "habilidade",
        NIVEIS,
    )
    m = criar_modelo(
        ef.u.admin_a,
        ef.ano.pk,
        nome=modalidade,
        modalidade=modalidade,
        escala_id=escala.pk,
        disciplina_id=(disciplina or ef.mat).pk,
    )
    m = publicar_modelo(ef.u.admin_a, m.pk)
    return m, {n.sigla: n for n in escala.niveis.all()}


# --- Resolução do modelo da turma --------------------------------------------------------------


def test_modelo_da_turma_ignora_modelos_de_disciplina(ef):
    assert modelo_da_turma(ef.t_a1) is None
    conceitos(ef)  # modelo só da disciplina
    assert modelo_da_turma(ef.t_a1) is None
    m = modelo_parecer(ef)
    assert modelo_da_turma(ef.t_a1) == m
    assert modelo_da_turma(ef.t_a1_outra) == m  # mesma etapa
    outro = criar_modelo(
        ef.u.admin_a, ef.ano.pk, nome="Escola", modalidade="parecer", escola_id=ef.a2.pk
    )
    publicar_modelo(ef.u.admin_a, outro.pk)
    assert modelo_da_turma(ef.t_a1) == m  # modelo de outra escola não vale


# --- Parecer -------------------------------------------------------------------------------------


def test_so_turma_de_parecer_aceita_parecer_geral(ef):
    with pytest.raises(ValidationError, match="não usa parecer"):
        registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, TXT)
    modelo_parecer(ef)
    p = registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, TXT)
    assert (p.texto, p.autor) == (TXT, ef.u.prof_a1) and p.turma_disciplina is None


def test_parecer_substitui_e_audita_so_tamanhos(ef):
    modelo_parecer(ef)
    registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, TXT)
    registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, TXT)  # igual: não audita
    registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, TXT + " Muito bem.")
    assert ParecerDescritivo.objects.count() == 1
    log = list(RegistroAuditoria.objects.filter(acao="parecer.registrado").order_by("id"))
    assert len(log) == 2
    assert log[0].antes is None and log[0].depois == {"tamanho": len(TXT)}
    assert log[1].antes == {"tamanho": len(TXT)}
    tudo = str(list(RegistroAuditoria.objects.values_list("antes", "depois", "contexto")))
    assert "rodas de conversa" not in tudo and "Fictíci" not in tudo


def test_parecer_por_disciplina_exige_modelo_de_parecer_na_disciplina(ef):
    modelo_parecer(ef)
    p = registrar_parecer(
        ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, TXT, turma_disciplina_id=ef.g_mat.pk
    )  # o modelo da etapa também vale para a disciplina
    assert p.turma_disciplina_id == ef.g_mat.pk
    registrar_parecer(
        ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, TXT
    )  # geral convive com o da disciplina
    assert ParecerDescritivo.objects.count() == 2
    conceitos(ef, disciplina=ef.por)
    with pytest.raises(ValidationError, match="disciplina não usa parecer"):
        registrar_parecer(
            ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, TXT, turma_disciplina_id=ef.g_por.pk
        )


@pytest.mark.parametrize("texto", [None, "", "   \n ", "x" * 4001, 123, b"abc", ["a"]])
def test_texto_invalido(ef, texto):
    modelo_parecer(ef)
    with pytest.raises(ValidationError):
        registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, texto)
    assert not ParecerDescritivo.objects.exists()


def test_texto_limite_e_caracteres_de_controle(ef):
    modelo_parecer(ef)
    p = registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, "x" * 4000)
    assert len(p.texto) == 4000
    p = registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, "linha 1\nlinha\x00 2\x07")
    assert p.texto == "linha 1\nlinha 2"


def test_parecer_de_disciplina_de_outra_turma_ou_periodo_de_outro_ano(ef):
    modelo_parecer(ef)
    from apps.estrutura_academica.models import TurmaDisciplina

    g_outra = TurmaDisciplina.objects.create(
        turma=ef.t_a1_outra, disciplina=ef.mat, professor=ef.u.prof_a1
    )
    with pytest.raises(ValidationError):
        registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, TXT, turma_disciplina_id=g_outra.pk)
    for pid in (ef.p_outro_ano.pk, 999999, "x", None):
        with pytest.raises(ValidationError):
            registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, pid, TXT)
    assert not ParecerDescritivo.objects.exists()


def test_parecer_so_para_matricula_ativa(ef):
    modelo_parecer(ef)
    encerrar_matricula(ef.sec_a1, ef.m_maria.pk, "transferida", "mudou de cidade")
    with pytest.raises(ValidationError, match="situação"):
        registrar_parecer(ef.u.prof_a1, ef.m_maria.pk, ef.p1.pk, TXT)


# --- Autorização ----------------------------------------------------------------------------------


def test_quem_registra_parecer(ef):
    modelo_parecer(ef)
    for quem in (ef.sec_a1, ef.u.gestor_a1, ef.u.admin_a, ef.u.superuser):
        registrar_parecer(quem, ef.m_joao.pk, ef.p1.pk, TXT + str(quem.pk))
    with pytest.raises(PermissionDenied):
        registrar_parecer(
            ef.prof2, ef.m_joao.pk, ef.p1.pk, TXT
        )  # professor sem disciplina na turma


def test_fora_do_escopo_e_404(ef):
    modelo_parecer(ef)
    for quem in (ef.u.gestor_b1, ef.gestor_a2):
        with pytest.raises(Http404):
            registrar_parecer(quem, ef.m_joao.pk, ef.p1.pk, TXT)
        with pytest.raises(Http404):
            registrar_desenvolvimento(quem, ef.m_joao.pk, ef.p1.pk, CAMPO, TXT)
        with pytest.raises(Http404):
            registros_da_matricula(quem, ef.m_joao.pk)
    for mid in ("x", None, 999999):
        with pytest.raises(Http404):
            registrar_parecer(ef.u.prof_a1, mid, ef.p1.pk, TXT)


def test_coordenador_so_com_a_chave(ef):
    modelo_parecer(ef)
    coord = Usuario.objects.create_user(email="coord.f@exemplo.invalid")
    Vinculo.objects.create(usuario=coord, papel=Papel.COORDENADOR, rede=ef.rede_a, escola=ef.a1)
    verificar(coord)
    with pytest.raises(PermissionDenied):
        registrar_parecer(coord, ef.m_joao.pk, ef.p1.pk, TXT)
    atualizar_configuracao(ef.u.admin_a, ef.rede_a.pk, coordenador_pode_lancar=True)
    registrar_parecer(coord, ef.m_joao.pk, ef.p1.pk, TXT)


def test_superusuario_marca_privilegiado(ef):
    modelo_parecer(ef)
    registrar_parecer(ef.u.superuser, ef.m_joao.pk, ef.p1.pk, TXT)
    r = RegistroAuditoria.objects.get(acao="parecer.registrado")
    assert r.contexto["acesso_privilegiado"] is True


# --- Travas: período, prazo, ano -----------------------------------------------------------------


def test_periodo_fechado_prazo_e_ano_fechado(ef):
    modelo_parecer(ef)
    registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, TXT)
    fechar_periodo(ef.u.gestor_a1, ef.t_a1.pk, ef.p1.pk, permitir_pendencias=True)
    for acao in (
        lambda: registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, "outro texto"),
        lambda: registrar_desenvolvimento(ef.u.gestor_a1, ef.m_joao.pk, ef.p1.pk, CAMPO, TXT),
    ):
        with pytest.raises(ValidationError, match="fechado"):
            acao()
    ef.p2.prazo_lancamento = timezone.localdate() - timedelta(days=1)
    ef.p2.save()
    with pytest.raises(ValidationError, match="prazo"):
        registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p2.pk, TXT)
    registrar_parecer(ef.u.gestor_a1, ef.m_joao.pk, ef.p2.pk, TXT)  # gestão ainda pode
    fechar_periodo(ef.u.gestor_a1, ef.t_a1.pk, ef.p2.pk, permitir_pendencias=True)
    fechar_ano(ef.u.gestor_a1, ef.t_a1.pk)
    with pytest.raises(ValidationError, match="fechado"):
        registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, TXT)


def test_ano_fechado_trava_registro_mesmo_com_periodo_reaberto_por_outro_caminho(ef):
    modelo_parecer(ef)
    for p in (ef.p1, ef.p2):
        for m in (ef.m_joao, ef.m_maria):
            registrar_parecer(ef.u.prof_a1, m.pk, p.pk, TXT)
        fechar_periodo(ef.u.gestor_a1, ef.t_a1.pk, p.pk)
    fechar_ano(ef.u.gestor_a1, ef.t_a1.pk)
    from apps.avaliacao.models import FechamentoPeriodo

    FechamentoPeriodo.objects.filter(turma=ef.t_a1).update(estado="aberto")  # contorna de propósito
    with pytest.raises(ValidationError, match="ano"):
        registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, "novo")
    with pytest.raises(ValidationError, match="ano"):
        registrar_desenvolvimento(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, CAMPO, "novo")


# --- Desenvolvimento ----------------------------------------------------------------------------


def test_desenvolvimento_por_campo_e_unico_por_periodo(ef):
    modelo_parecer(ef)
    for campo in ("eu_outro_nos", "corpo_gestos_movimentos"):
        registrar_desenvolvimento(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, campo, TXT)
    registrar_desenvolvimento(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, CAMPO, TXT + " Mais.")
    assert RegistroDesenvolvimento.objects.count() == 2
    assert RegistroDesenvolvimento.objects.get(campo=CAMPO).texto.endswith("Mais.")
    log = RegistroAuditoria.objects.filter(acao="desenvolvimento.registrado")
    registrar_desenvolvimento(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, CAMPO, TXT + " Mais.")  # igual
    assert log.count() == 3 and "rodas" not in str(list(log.values_list("depois", flat=True)))


@pytest.mark.parametrize("campo", ["", "outro", None, 3])
def test_campo_de_experiencia_invalido(ef, campo):
    modelo_parecer(ef)
    with pytest.raises(ValidationError):
        registrar_desenvolvimento(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, campo, TXT)


def test_desenvolvimento_exige_turma_de_parecer_e_limite_de_texto(ef):
    with pytest.raises(ValidationError, match="parecer"):
        registrar_desenvolvimento(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, CAMPO, TXT)
    modelo_parecer(ef)
    with pytest.raises(ValidationError):
        registrar_desenvolvimento(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, CAMPO, "x" * 2001)
    registrar_desenvolvimento(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, CAMPO, "x" * 2000)


# --- Conceitos e habilidades --------------------------------------------------------------------


def test_lancar_conceito_troca_o_nivel_e_audita(ef):
    m, niv = conceitos(ef)
    c = lancar_conceito(ef.u.prof_a1, ef.g_mat.pk, ef.m_joao.pk, ef.p1.pk, niv["E"].pk)
    assert (c.nivel.sigla, c.modelo) == ("E", m)
    lancar_conceito(ef.u.prof_a1, ef.g_mat.pk, ef.m_joao.pk, ef.p1.pk, niv["E"].pk)  # igual
    lancar_conceito(ef.u.prof_a1, ef.g_mat.pk, ef.m_joao.pk, ef.p1.pk, niv["D"].pk)
    assert ConceitoLancado.objects.count() == 1
    log = list(RegistroAuditoria.objects.filter(acao="conceito.lancado").order_by("id"))
    assert len(log) == 2 and log[1].antes == {"sigla": "E"} and log[1].depois == {"sigla": "D"}


def test_habilidades_exigem_descritor_e_permitem_varios(ef):
    m, niv = conceitos(ef, "habilidades", disciplina=ef.por)
    args = (ef.u.prof_a1, ef.g_por.pk, ef.m_joao.pk, ef.p1.pk, niv["D"].pk)
    with pytest.raises(ValidationError, match="habilidade"):
        lancar_conceito(*args)
    with pytest.raises(ValidationError):
        lancar_conceito(*args, descritor="x" * 121)
    lancar_conceito(*args, descritor="  Lê   frases  curtas ")
    lancar_conceito(*args, descritor="Escreve o próprio nome")
    assert ConceitoLancado.objects.filter(descritor="Lê frases curtas").count() == 1
    assert ConceitoLancado.objects.count() == 2


def test_conceito_recusa_descritor_e_modelo_errado(ef):
    _, niv = conceitos(ef)
    with pytest.raises(ValidationError, match="não usa habilidade"):
        lancar_conceito(
            ef.u.prof_a1, ef.g_mat.pk, ef.m_joao.pk, ef.p1.pk, niv["D"].pk, descritor="x"
        )
    with pytest.raises(ValidationError, match="não usa conceitos"):  # português sem modelo
        lancar_conceito(ef.u.prof_a1, ef.g_por.pk, ef.m_joao.pk, ef.p1.pk, niv["D"].pk)


def test_nivel_de_outra_escala_ou_inexistente(ef):
    _, niv = conceitos(ef)
    outra = criar_escala(ef.u.admin_a, ef.rede_a.pk, "Outra", "conceito", NIVEIS)
    for nid in (outra.niveis.first().pk, 999999, "x", None):
        with pytest.raises(ValidationError, match="Nível"):
            lancar_conceito(ef.u.prof_a1, ef.g_mat.pk, ef.m_joao.pk, ef.p1.pk, nid)
    assert not ConceitoLancado.objects.exists()


def test_conceito_autorizacao_e_matricula_de_outra_turma(ef):
    _, niv = conceitos(ef)
    with pytest.raises(PermissionDenied):
        lancar_conceito(ef.prof2, ef.g_mat.pk, ef.m_joao.pk, ef.p1.pk, niv["D"].pk)
    with pytest.raises(Http404):
        lancar_conceito(ef.u.gestor_b1, ef.g_mat.pk, ef.m_joao.pk, ef.p1.pk, niv["D"].pk)
    from datetime import date

    from apps.estudantes.models import Estudante
    from apps.matriculas.services import matricular

    paulo = Estudante.objects.create(
        rede=ef.rede_a,
        escola_cadastro=ef.a1,
        nome_completo="Paulo Fictício",
        data_nascimento=date(2015, 1, 1),
    )
    outro = matricular(ef.sec_a1, paulo.pk, ef.t_a1_outra.pk)
    with pytest.raises(ValidationError, match="não pertence"):
        lancar_conceito(ef.u.prof_a1, ef.g_mat.pk, outro.pk, ef.p1.pk, niv["D"].pk)


def test_conceito_respeita_fechamento_do_periodo(ef):
    _, niv = conceitos(ef)
    fechar_periodo(ef.u.gestor_a1, ef.t_a1.pk, ef.p1.pk, permitir_pendencias=True)
    with pytest.raises(ValidationError, match="fechado"):
        lancar_conceito(ef.u.prof_a1, ef.g_mat.pk, ef.m_joao.pk, ef.p1.pk, niv["D"].pk)


# --- Leitura -----------------------------------------------------------------------------------


def test_leitura_dos_registros_e_escopo(ef):
    modelo_parecer(ef)
    registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, TXT)
    registrar_desenvolvimento(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, CAMPO, TXT)
    r = registros_da_matricula(ef.u.prof_a1, ef.m_joao.pk)
    assert len(r["pareceres"]) == 1 and len(r["desenvolvimento"]) == 1 and r["conceitos"] == []
    assert registros_da_matricula(ef.sec_a1, ef.m_joao.pk)["pareceres"]
    with pytest.raises(Http404):
        registros_da_matricula(ef.prof2, ef.m_joao.pk)  # professor sem vínculo com a turma


# --- Fechamento da Educação Infantil -------------------------------------------------------------


def test_pendencia_de_periodo_na_educacao_infantil_e_parecer_geral(ef):
    modelo_parecer(ef)
    assert {m for m, _ in pendencias_do_periodo(ef.t_a1, ef.p1)} == {ef.m_joao.pk, ef.m_maria.pk}
    registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, TXT)
    assert {m for m, _ in pendencias_do_periodo(ef.t_a1, ef.p1)} == {ef.m_maria.pk}
    registrar_parecer(
        ef.u.prof_a1, ef.m_maria.pk, ef.p1.pk, TXT, turma_disciplina_id=ef.g_mat.pk
    )  # de disciplina não conta como geral
    assert {m for m, _ in pendencias_do_periodo(ef.t_a1, ef.p1)} == {ef.m_maria.pk}
    with pytest.raises(ValidationError, match="sem lançamento"):
        fechar_periodo(ef.u.gestor_a1, ef.t_a1.pk, ef.p1.pk)


def test_fechar_ano_na_educacao_infantil_nao_reprova_nem_exige_nota(ef):
    modelo_parecer(ef)
    encerrar_matricula(ef.sec_a1, ef.m_maria.pk, "transferida", "mudou de cidade")
    registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, TXT)
    registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p2.pk, TXT)
    fechar_periodo(ef.u.gestor_a1, ef.t_a1.pk, ef.p1.pk)
    fechar_periodo(ef.u.gestor_a1, ef.t_a1.pk, ef.p2.pk)
    assert fechar_ano(ef.u.gestor_a1, ef.t_a1.pk) == {"aprovado": 1, "transferido": 1}
    r = resultado_final(ef.u.gestor_a1, ef.m_joao.pk)
    assert r.situacao == "aprovado"
    assert r.explicacao == [{"passo": "educacao_infantil_sem_retencao"}]
    reabrir_ano(ef.u.gestor_a1, ef.t_a1.pk, "justificativa suficiente para o teste")
    assert (
        not ParecerDescritivo.objects.filter(matricula=ef.m_joao).count() == 0
    )  # texto preservado


def test_turma_sem_modelo_de_parecer_continua_exigindo_notas(ef):
    fechar_periodo(ef.u.gestor_a1, ef.t_a1.pk, ef.p1.pk, permitir_pendencias=True)
    fechar_periodo(ef.u.gestor_a1, ef.t_a1.pk, ef.p2.pk, permitir_pendencias=True)
    with pytest.raises(ValidationError, match="sem nota"):
        fechar_ano(ef.u.gestor_a1, ef.t_a1.pk)


# --- Banco -----------------------------------------------------------------------------------


def test_banco_e_modelos_recusam_registros_incoerentes(ef):
    modelo_parecer(ef)
    p = registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, TXT)
    if connection.vendor == "postgresql":  # unicidade com NULL (nulls_distinct=False) só no PG
        with pytest.raises(IntegrityError), transaction.atomic():
            ParecerDescritivo.objects.bulk_create(
                [
                    ParecerDescritivo(
                        matricula=ef.m_joao, periodo=ef.p1, texto="dup", autor=ef.u.prof_a1
                    )
                ]
            )
    with pytest.raises(ValidationError):
        ParecerDescritivo(
            matricula=ef.m_joao, periodo=ef.p_outro_ano, texto="x", autor=ef.u.prof_a1
        ).save()
    d = registrar_desenvolvimento(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, CAMPO, TXT)
    with pytest.raises(IntegrityError), transaction.atomic():
        RegistroDesenvolvimento.objects.bulk_create(
            [
                RegistroDesenvolvimento(
                    matricula=ef.m_joao, periodo=ef.p1, campo=CAMPO, texto="d", autor=ef.u.prof_a1
                )
            ]
        )
    assert p.pk and d.pk


def test_conceito_recusa_nivel_de_outra_escala_no_modelo(ef):
    m, niv = conceitos(ef)
    outra = criar_escala(ef.u.admin_a, ef.rede_a.pk, "Outra", "conceito", NIVEIS)
    with pytest.raises(ValidationError):
        ConceitoLancado(
            matricula=ef.m_joao,
            turma_disciplina=ef.g_mat,
            periodo=ef.p1,
            nivel=outra.niveis.first(),
            modelo=m,
        ).save()


# --- Concorrência (PostgreSQL) ---------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(connection.vendor != "postgresql", reason="concorrência real só no PostgreSQL")
def test_registros_simultaneos_do_mesmo_parecer_geram_um_so_registro(ef):
    modelo_parecer(ef)
    erros = []

    def tarefa(i):
        try:
            registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, f"{TXT} {i}")
        except Exception as exc:  # noqa: BLE001
            erros.append(exc)
        finally:
            connection.close()

    ts = [threading.Thread(target=tarefa, args=(i,)) for i in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not erros
    assert ParecerDescritivo.objects.filter(matricula=ef.m_joao, periodo=ef.p1).count() == 1


def test_pendencias_em_lote_iguais_as_individuais_em_turma_de_parecer(ef):
    modelo_parecer(ef)
    registrar_parecer(ef.u.prof_a1, ef.m_joao.pk, ef.p1.pk, TXT)
    registrar_parecer(
        ef.u.prof_a1, ef.m_maria.pk, ef.p1.pk, TXT, turma_disciplina_id=ef.g_mat.pk
    )  # de disciplina não conta
    pares = [(ef.t_a1, ef.p1), (ef.t_a1, ef.p2)]
    lote = pendencias_em_lote(pares)
    for turma, periodo in pares:
        esperado = pendencias_do_periodo(turma, periodo)
        assert lote[(turma.pk, periodo.pk)] == esperado
    assert lote[(ef.t_a1.pk, ef.p1.pk)] == [(ef.m_maria.pk, None)]  # o caminho de parecer valeu
    assert pendencias_em_lote([]) == {}


def _modelo_publicado(ef, modalidade, **escopo):
    criterios = (
        [{"nome": "Tudo", "pontuacao_maxima": "10"}] if modalidade == "nota_numerica" else None
    )
    m = criar_modelo(
        ef.u.admin_a,
        ef.ano.pk,
        nome=f"M {modalidade} {escopo}",
        modalidade=modalidade,
        criterios=criterios,
        **escopo,
    )
    return publicar_modelo(ef.u.admin_a, m.pk)


def _lote_igual_ao_individual(ef):
    pares = [(t, ef.p1) for t in (ef.t_a1, ef.t_a2)]
    lote = pendencias_em_lote(pares)
    for turma, periodo in pares:
        assert lote[(turma.pk, periodo.pk)] == pendencias_do_periodo(turma, periodo)
    return lote


def test_lote_escolhe_o_modelo_por_escola(ef):
    _modelo_publicado(ef, "parecer", escola_id=ef.a2.pk)  # vale só para a escola A2
    lote = _lote_igual_ao_individual(ef)
    assert all(g is not None for _m, g in lote[(ef.t_a1.pk, ef.p1.pk)])  # A1: notas
    assert all(g is None for _m, g in lote[(ef.t_a2.pk, ef.p1.pk)])  # A2: parecer


def test_lote_escolhe_o_modelo_por_etapa(ef):
    outra = Etapa.objects.create(rede=ef.rede_a, nome="2º ano")
    _modelo_publicado(ef, "parecer", etapa_id=outra.pk)  # outra etapa: não vale para as turmas
    lote = _lote_igual_ao_individual(ef)
    assert all(g is not None for _m, g in lote[(ef.t_a1.pk, ef.p1.pk)])


def test_lote_usa_o_modelo_mais_especifico(ef):
    _modelo_publicado(ef, "parecer")  # da rede inteira
    _modelo_publicado(ef, "nota_numerica", etapa_id=ef.etapa.pk)  # da etapa: mais específico, vence
    lote = _lote_igual_ao_individual(ef)
    assert all(g is not None for _m, g in lote[(ef.t_a1.pk, ef.p1.pk)])

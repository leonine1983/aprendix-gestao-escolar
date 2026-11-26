"""Etapa B: configuração da rede, escalas, modelos de avaliação versionados e coordenador."""

import threading
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection, transaction
from django.http import Http404

from apps.auditoria.models import RegistroAuditoria
from apps.avaliacao.configuracao import (
    atualizar_configuracao,
    criar_escala,
    criar_modelo,
    definir_criterios,
    modelo_aplicavel,
    nova_versao,
    publicar_modelo,
    substituir_niveis,
)
from apps.avaliacao.models import (
    ConfiguracaoAvaliacao,
    CriterioAvaliacao,
    EstadoModelo,
    ModeloAvaliacao,
    NivelEscala,
)
from apps.avaliacao.services import decidir_conselho, lancar_nota, lancar_recuperacao
from apps.estrutura_academica.models import Disciplina, Etapa, TurmaDisciplina
from apps.identidade.models import Usuario
from apps.instituicoes.models import Papel, Vinculo
from tests.helpers import verificar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db

CRIT = [
    {"nome": "Prova", "pontuacao_maxima": "4"},
    {"nome": "Trabalho", "pontuacao_maxima": "3"},
    {"nome": "Participação", "pontuacao_maxima": "2"},
    {"nome": "Atividades", "pontuacao_maxima": "1"},
]
NIVEIS = [
    {"sigla": "A", "descricao": "Atingiu"},
    {"sigla": "P", "descricao": "Parcialmente"},
    {"sigla": "N", "descricao": "Não atingiu"},
]


@pytest.fixture
def mo(_av):  # noqa: F811
    m = SimpleNamespace(**vars(_av))
    m.coord = Usuario.objects.create_user(email="coord.mo@exemplo.invalid")
    Vinculo.objects.create(usuario=m.coord, papel=Papel.COORDENADOR, rede=m.rede_a, escola=m.a1)
    verificar(m.coord)
    return m


def modelo(mo, quem=None, **kw):
    dados = {"nome": "Modelo padrão", "modalidade": "nota_numerica", "criterios": CRIT}
    dados.update(kw)
    return criar_modelo(quem or mo.u.admin_a, mo.ano.pk, **dados)


# --- Configuração da rede -----------------------------------------------------------------


def test_sem_registro_valem_os_padroes(mo):
    c = ConfiguracaoAvaliacao.objects.filter(rede=mo.rede_a)
    assert not c.exists()
    from apps.avaliacao.configuracao import configuracao_da_rede

    padrao = configuracao_da_rede(mo.rede_a.pk)
    assert not padrao.coordenador_pode_lancar
    assert not padrao.dependencia_habilitada
    assert not padrao.escola_pode_personalizar


def test_admin_atualiza_e_audita_antes_depois(mo):
    atualizar_configuracao(mo.u.admin_a, mo.rede_a.pk, coordenador_pode_lancar=True)
    r = RegistroAuditoria.objects.get(acao="avaliacao.config_atualizada")
    assert r.antes["coordenador_pode_lancar"] is False
    assert r.depois["coordenador_pode_lancar"] is True


def test_sem_mudanca_nao_audita(mo):
    atualizar_configuracao(mo.u.admin_a, mo.rede_a.pk, coordenador_pode_lancar=False)
    assert not RegistroAuditoria.objects.filter(acao="avaliacao.config_atualizada").exists()


def test_dependencia_exige_limite_valido(mo):
    for lim in (None, 0, 21, -1):
        with pytest.raises(ValidationError):
            atualizar_configuracao(
                mo.u.admin_a,
                mo.rede_a.pk,
                dependencia_habilitada=True,
                dependencia_max_disciplinas=lim,
            )
    c = atualizar_configuracao(
        mo.u.admin_a, mo.rede_a.pk, dependencia_habilitada=True, dependencia_max_disciplinas=2
    )
    assert c.dependencia_max_disciplinas == 2
    c = atualizar_configuracao(mo.u.admin_a, mo.rede_a.pk, dependencia_habilitada=False)
    assert c.dependencia_max_disciplinas is None


@pytest.mark.parametrize(
    "campos",
    [
        {},
        {"nome": "x"},
        {"coordenador_pode_lancar": "sim"},
        {"coordenador_pode_lancar": 1},
        {"dependencia_max_disciplinas": True},
        {"dependencia_max_disciplinas": "3"},
    ],
)
def test_configuracao_recusa_entradas_invalidas(mo, campos):
    with pytest.raises(ValidationError):
        atualizar_configuracao(mo.u.admin_a, mo.rede_a.pk, **campos)


def test_banco_exige_limite_quando_dependencia_habilitada(mo):
    with pytest.raises(IntegrityError), transaction.atomic():
        ConfiguracaoAvaliacao.objects.create(rede=mo.rede_a, dependencia_habilitada=True)


def test_so_admin_da_rede_altera_config(mo):
    for quem in (mo.u.gestor_a1, mo.sec_a1, mo.u.prof_a1, mo.coord):
        with pytest.raises(PermissionDenied):
            atualizar_configuracao(quem, mo.rede_a.pk, coordenador_pode_lancar=True)
    with pytest.raises(Http404):
        atualizar_configuracao(mo.u.gestor_b1, mo.rede_a.pk, coordenador_pode_lancar=True)
    for rid in ("x", None, 99999):
        with pytest.raises(Http404):
            atualizar_configuracao(mo.u.admin_a, rid, coordenador_pode_lancar=True)
    assert not ConfiguracaoAvaliacao.objects.exists()


def test_superusuario_altera_config_com_marca(mo):
    atualizar_configuracao(mo.u.superuser, mo.rede_a.pk, escola_pode_personalizar=True)
    r = RegistroAuditoria.objects.get(acao="avaliacao.config_atualizada")
    assert r.contexto["acesso_privilegiado"] is True


# --- Coordenador lança notas só se a rede habilitar -----------------------------------------


def test_coordenador_nao_lanca_por_padrao_e_lanca_com_a_chave(mo):
    with pytest.raises(PermissionDenied):
        lancar_nota(mo.coord, mo.g_mat.pk, mo.m_joao.pk, mo.p1.pk, 7)
    atualizar_configuracao(mo.u.admin_a, mo.rede_a.pk, coordenador_pode_lancar=True)
    nota = lancar_nota(mo.coord, mo.g_mat.pk, mo.m_joao.pk, mo.p1.pk, 7)
    assert nota.valor == D("7.00")
    assert lancar_recuperacao(mo.coord, mo.g_mat.pk, mo.m_joao.pk, 6).valor == D("6.00")
    atualizar_configuracao(mo.u.admin_a, mo.rede_a.pk, coordenador_pode_lancar=False)
    with pytest.raises(PermissionDenied):
        lancar_nota(mo.coord, mo.g_mat.pk, mo.m_joao.pk, mo.p1.pk, 8)


def test_chave_da_rede_a_nao_vale_na_rede_b(mo):
    atualizar_configuracao(mo.u.admin_a, mo.rede_a.pk, coordenador_pode_lancar=True)
    coord_b = Usuario.objects.create_user(email="coord.b@exemplo.invalid")
    Vinculo.objects.create(usuario=coord_b, papel=Papel.COORDENADOR, rede=mo.rede_b, escola=mo.b1)
    verificar(coord_b)
    with pytest.raises(Http404):  # nem enxerga a disciplina da rede A
        lancar_nota(coord_b, mo.g_mat.pk, mo.m_joao.pk, mo.p1.pk, 7)


def test_chave_nao_vale_para_outra_escola_do_coordenador(mo):
    atualizar_configuracao(mo.u.admin_a, mo.rede_a.pk, coordenador_pode_lancar=True)
    coord_a2 = Usuario.objects.create_user(email="coord.a2@exemplo.invalid")
    Vinculo.objects.create(usuario=coord_a2, papel=Papel.COORDENADOR, rede=mo.rede_a, escola=mo.a2)
    verificar(coord_a2)
    with pytest.raises((Http404, PermissionDenied)):
        lancar_nota(coord_a2, mo.g_mat.pk, mo.m_joao.pk, mo.p1.pk, 7)


def test_coordenador_nunca_decide_conselho(mo):
    atualizar_configuracao(mo.u.admin_a, mo.rede_a.pk, coordenador_pode_lancar=True)
    with pytest.raises(PermissionDenied):
        decidir_conselho(mo.coord, mo.g_mat.pk, mo.m_joao.pk, "justificativa suficiente")


# --- Escalas ----------------------------------------------------------------------------------


def test_cria_escala_com_niveis_em_ordem_e_audita(mo):
    e = criar_escala(mo.u.admin_a, mo.rede_a.pk, "  Conceitos  básicos ", "habilidade", NIVEIS)
    assert e.nome == "Conceitos básicos"
    assert [n.sigla for n in e.niveis.all()] == ["A", "P", "N"]
    assert RegistroAuditoria.objects.filter(acao="avaliacao.escala_criada").count() == 1


@pytest.mark.parametrize(
    ("nome", "tipo", "niveis"),
    [
        ("", "conceito", NIVEIS),
        ("x" * 61, "conceito", NIVEIS),
        ("E", "outro", NIVEIS),
        ("E", "conceito", NIVEIS[:1]),
        ("E", "conceito", NIVEIS * 4),
        ("E", "conceito", [{"sigla": "A", "descricao": "x"}, {"sigla": "a", "descricao": "y"}]),
        ("E", "conceito", [{"sigla": "", "descricao": "x"}, {"sigla": "B", "descricao": "y"}]),
        (
            "E",
            "conceito",
            [{"sigla": "A" * 11, "descricao": "x"}, {"sigla": "B", "descricao": "y"}],
        ),
        (
            "E",
            "conceito",
            [{"sigla": "A", "descricao": "x" * 101}, {"sigla": "B", "descricao": "y"}],
        ),
        (
            "E",
            "conceito",
            [{"sigla": "A", "descricao": "x", "extra": 1}, {"sigla": "B", "descricao": "y"}],
        ),
        ("E", "conceito", "texto"),
    ],
)
def test_escala_invalida(mo, nome, tipo, niveis):
    with pytest.raises(ValidationError):
        criar_escala(mo.u.admin_a, mo.rede_a.pk, nome, tipo, niveis)
    assert not NivelEscala.objects.exists()


def test_nome_de_escala_unico_na_rede(mo):
    criar_escala(mo.u.admin_a, mo.rede_a.pk, "E", "conceito", NIVEIS)
    with pytest.raises(ValidationError):
        criar_escala(mo.u.admin_a, mo.rede_a.pk, "E", "habilidade", NIVEIS)


def test_escala_so_admin_da_rede(mo):
    for quem in (mo.u.gestor_a1, mo.coord, mo.u.prof_a1):
        with pytest.raises(PermissionDenied):
            criar_escala(quem, mo.rede_a.pk, "E", "conceito", NIVEIS)
    with pytest.raises(Http404):
        criar_escala(mo.u.gestor_b1, mo.rede_a.pk, "E", "conceito", NIVEIS)


def test_substituir_niveis_ate_ser_usada_por_modelo_publicado(mo):
    e = criar_escala(mo.u.admin_a, mo.rede_a.pk, "E", "conceito", NIVEIS)
    substituir_niveis(mo.u.admin_a, e.pk, NIVEIS[:2])
    assert e.niveis.count() == 2
    r = RegistroAuditoria.objects.get(acao="avaliacao.escala_niveis_substituidos")
    assert len(r.antes["niveis"]) == 3 and len(r.depois["niveis"]) == 2
    m = criar_modelo(mo.u.admin_a, mo.ano.pk, nome="C", modalidade="conceito", escala_id=e.pk)
    substituir_niveis(mo.u.admin_a, e.pk, NIVEIS)  # rascunho ainda não congela
    publicar_modelo(mo.u.admin_a, m.pk)
    with pytest.raises(ValidationError, match="publicado"):
        substituir_niveis(mo.u.admin_a, e.pk, NIVEIS[:2])
    assert e.niveis.count() == 3


def test_substituir_niveis_permissoes(mo):
    e = criar_escala(mo.u.admin_a, mo.rede_a.pk, "E", "conceito", NIVEIS)
    with pytest.raises(PermissionDenied):
        substituir_niveis(mo.u.gestor_a1, e.pk, NIVEIS)
    with pytest.raises(Http404):
        substituir_niveis(mo.u.gestor_b1, e.pk, NIVEIS)
    with pytest.raises(Http404):
        substituir_niveis(mo.u.admin_a, "x", NIVEIS)


# --- Modelos: criação e publicação ------------------------------------------------------------


def test_modelo_4_3_2_1_publica_e_audita(mo):
    m = modelo(mo)
    assert (m.versao, m.estado) == (1, EstadoModelo.RASCUNHO)
    assert [(c.nome, c.pontuacao_maxima) for c in m.criterios.all()][0] == ("Prova", D("4.00"))
    p = publicar_modelo(mo.u.admin_a, m.pk)
    assert p.estado == EstadoModelo.PUBLICADO and p.publicado_em
    assert RegistroAuditoria.objects.filter(acao="avaliacao.modelo_publicado").count() == 1


def test_soma_diferente_do_total_nao_publica(mo):
    m = modelo(mo, criterios=CRIT[:3])  # 9 de 10
    with pytest.raises(ValidationError, match="soma"):
        publicar_modelo(mo.u.admin_a, m.pk)
    m.refresh_from_db()
    assert m.estado == EstadoModelo.RASCUNHO


def test_modelo_sem_criterios_nao_publica(mo):
    m = modelo(mo, criterios=None)
    with pytest.raises(ValidationError, match="critérios"):
        publicar_modelo(mo.u.admin_a, m.pk)


def test_pontuacao_total_configuravel(mo):
    m = modelo(
        mo,
        pontuacao_total="100",
        criterios=[
            {"nome": "A", "pontuacao_maxima": "60"},
            {"nome": "B", "pontuacao_maxima": "40"},
        ],
    )
    assert publicar_modelo(mo.u.admin_a, m.pk).pontuacao_total == D("100.00")


@pytest.mark.parametrize(
    "criterios",
    [
        [],
        "x",
        ["x"],
        [{"nome": "", "pontuacao_maxima": "1"}],
        [{"nome": "A", "pontuacao_maxima": "0"}],
        [{"nome": "A", "pontuacao_maxima": "-1"}],
        [{"nome": "A", "pontuacao_maxima": "1.234"}],
        [{"nome": "A", "pontuacao_maxima": "abc"}],
        [{"nome": "A", "pontuacao_maxima": True}],
        [{"nome": "A", "pontuacao_maxima": None}],
        [{"nome": "A", "pontuacao_maxima": "NaN"}],
        [{"nome": "A", "pontuacao_maxima": "Infinity"}],
        [{"nome": "A", "pontuacao_maxima": "1"}, {"nome": "a", "pontuacao_maxima": "1"}],
        [{"nome": "A" * 61, "pontuacao_maxima": "1"}],
        [{"nome": "A", "pontuacao_maxima": "1", "peso": 3}],
        [{"nome": str(i), "pontuacao_maxima": "1"} for i in range(11)],
    ],
)
def test_criterios_invalidos_nao_criam_modelo(mo, criterios):
    with pytest.raises(ValidationError):
        modelo(mo, criterios=criterios)
    assert not ModeloAvaliacao.objects.exists()


@pytest.mark.parametrize(
    "kw",
    [
        {"nome": ""},
        {"nome": "x" * 81},
        {"modalidade": "outra"},
        {"pontuacao_total": "0"},
        {"pontuacao_total": "-5"},
        {"pontuacao_total": "101"},
        {"modalidade": "conceito", "criterios": None},  # sem escala
        {"modalidade": "parecer", "criterios": CRIT},  # parecer não tem critérios
        {"escala_id": 1},  # nota numérica não usa escala
    ],
)
def test_modelo_invalido(mo, kw):
    with pytest.raises((ValidationError, Http404)):
        modelo(mo, **kw)
    assert not ModeloAvaliacao.objects.exists()


def test_escala_do_tipo_errado_ou_de_outra_rede(mo):
    hab = criar_escala(mo.u.admin_a, mo.rede_a.pk, "H", "habilidade", NIVEIS)
    con = criar_escala(mo.u.admin_a, mo.rede_a.pk, "C", "conceito", NIVEIS)
    with pytest.raises(ValidationError):
        modelo(mo, modalidade="conceito", escala_id=hab.pk, criterios=None)
    with pytest.raises(ValidationError):
        modelo(mo, modalidade="habilidades", escala_id=con.pk, criterios=None)
    admin_b = Usuario.objects.create_user(email="admin.b.mo@exemplo.invalid")
    Vinculo.objects.create(usuario=admin_b, papel=Papel.ADMIN_REDE, rede=mo.rede_b)
    verificar(admin_b)
    with pytest.raises(ValidationError):
        criar_modelo(admin_b, mo.ano_b.pk, nome="x", modalidade="conceito", escala_id=con.pk)
    assert modelo(mo, modalidade="conceito", escala_id=con.pk, criterios=None).escala == con
    assert modelo(mo, modalidade="habilidades", escala_id=hab.pk, criterios=None).escala == hab


def test_parecer_nao_usa_escala_nem_criterios(mo):
    m = modelo(mo, modalidade="parecer", criterios=None)
    assert publicar_modelo(mo.u.admin_a, m.pk).estado == EstadoModelo.PUBLICADO


def test_itens_de_outra_rede_sao_recusados(mo):
    for kw in (
        {"etapa_id": mo.etapa_b.pk},
        {"escola_id": mo.b1.pk},
        {"disciplina_id": Disciplina.objects.create(rede=mo.rede_b, nome="X").pk},
        {"etapa_id": "abc"},
    ):
        with pytest.raises((ValidationError, Http404)):
            modelo(mo, **kw)
    assert not ModeloAvaliacao.objects.exists()


# --- Versionamento e imutabilidade -------------------------------------------------------------


def test_publicado_e_imutavel_em_todas_as_portas(mo):
    m = publicar_modelo(mo.u.admin_a, modelo(mo).pk)
    with pytest.raises(ValidationError):
        definir_criterios(mo.u.admin_a, m.pk, CRIT)
    with pytest.raises(ValidationError):
        publicar_modelo(mo.u.admin_a, m.pk)
    m.nome = "Outro"
    with pytest.raises(ValidationError):
        m.save()
    c = m.criterios.first()
    c.nome = "Mudou"
    with pytest.raises(ValidationError):
        c.save()
    with pytest.raises(ValidationError):
        c.delete()
    with pytest.raises(ValidationError):
        m.delete()
    with pytest.raises(ValidationError):
        CriterioAvaliacao(modelo=m, ordem=9, nome="Novo", pontuacao_maxima=1).save()
    m.refresh_from_db()
    assert m.nome == "Modelo padrão" and m.criterios.count() == 4


def test_rascunho_pode_ser_redefinido(mo):
    m = modelo(mo)
    definir_criterios(mo.u.admin_a, m.pk, [{"nome": "Única", "pontuacao_maxima": "10"}])
    assert m.criterios.count() == 1
    r = RegistroAuditoria.objects.get(acao="avaliacao.modelo_criterios_definidos")
    assert len(r.antes["criterios"]) == 4 and len(r.depois["criterios"]) == 1
    with pytest.raises(ValidationError):  # critérios inválidos não apagam os atuais
        definir_criterios(mo.u.admin_a, m.pk, [{"nome": "", "pontuacao_maxima": "1"}])
    assert m.criterios.count() == 1


def test_criterios_so_em_nota_numerica(mo):
    m = modelo(mo, modalidade="parecer", criterios=None)
    with pytest.raises(ValidationError):
        definir_criterios(mo.u.admin_a, m.pk, CRIT)


def test_nova_versao_copia_e_substitui_ao_publicar(mo):
    v1 = publicar_modelo(mo.u.admin_a, modelo(mo).pk)
    v2 = nova_versao(mo.u.admin_a, v1.pk)
    assert (v2.versao, v2.estado) == (2, EstadoModelo.RASCUNHO)
    assert v2.criterios.count() == 4
    definir_criterios(
        mo.u.admin_a,
        v2.pk,
        [{"nome": "P", "pontuacao_maxima": "5"}, {"nome": "T", "pontuacao_maxima": "5"}],
    )
    publicar_modelo(mo.u.admin_a, v2.pk)
    v1.refresh_from_db()
    assert v1.estado == EstadoModelo.SUBSTITUIDO
    assert v1.criterios.count() == 4  # a versão antiga continua intacta
    v3 = nova_versao(mo.u.admin_a, v1.pk)  # também vale a partir de uma versão substituída
    assert v3.versao == 3


def test_so_uma_versao_publicada_por_escopo(mo):
    a = publicar_modelo(mo.u.admin_a, modelo(mo).pk)
    b = nova_versao(mo.u.admin_a, a.pk)
    publicar_modelo(mo.u.admin_a, b.pk)
    escopo = ModeloAvaliacao.objects.filter(
        ano_letivo=mo.ano, escola=None, etapa=None, disciplina=None
    )
    assert escopo.filter(estado=EstadoModelo.PUBLICADO).count() == 1
    outro = modelo(mo, etapa_id=mo.etapa.pk)
    publicar_modelo(mo.u.admin_a, outro.pk)  # escopo diferente convive
    assert ModeloAvaliacao.objects.filter(estado=EstadoModelo.PUBLICADO).count() == 2


@pytest.mark.skipif(
    connection.vendor != "postgresql", reason="nulls_distinct=False só no PostgreSQL"
)
def test_banco_impede_versao_duplicada_no_escopo_inclusive_com_nulos(mo):
    m = modelo(mo)
    with pytest.raises(IntegrityError), transaction.atomic():
        ModeloAvaliacao.objects.create(
            rede=mo.rede_a,
            ano_letivo=mo.ano,
            nome="dup",
            versao=m.versao,
            modalidade="parecer",
            criado_por=mo.u.admin_a,
        )


def test_banco_impede_escala_incoerente_com_modalidade(mo):
    with pytest.raises(IntegrityError), transaction.atomic():
        ModeloAvaliacao.objects.create(
            rede=mo.rede_a,
            ano_letivo=mo.ano,
            nome="x",
            versao=9,
            modalidade="conceito",
            criado_por=mo.u.admin_a,
        )


def test_banco_impede_pontuacoes_nao_positivas(mo):
    m = modelo(mo)
    with pytest.raises(IntegrityError), transaction.atomic():
        ModeloAvaliacao.objects.filter(pk=m.pk).update(pontuacao_total=0)
    with pytest.raises(IntegrityError), transaction.atomic():
        CriterioAvaliacao.objects.filter(modelo=m).update(pontuacao_maxima=0)


def test_modelo_recusa_itens_de_outra_rede_no_save(mo):
    with pytest.raises(ValidationError):
        ModeloAvaliacao(
            rede=mo.rede_a,
            ano_letivo=mo.ano,
            etapa=mo.etapa_b,
            nome="x",
            versao=1,
            modalidade="parecer",
            criado_por=mo.u.admin_a,
        ).save()


# --- Autorização de modelos --------------------------------------------------------------------


def test_modelo_da_rede_so_admin(mo):
    for quem in (mo.u.gestor_a1, mo.coord, mo.u.prof_a1, mo.sec_a1):
        with pytest.raises(PermissionDenied):
            modelo(mo, quem)
    with pytest.raises(Http404):
        modelo(mo, mo.u.gestor_b1)
    assert not ModeloAvaliacao.objects.exists()


def test_gestor_so_cria_modelo_da_escola_se_a_rede_permitir(mo):
    with pytest.raises(PermissionDenied):
        modelo(mo, mo.u.gestor_a1, escola_id=mo.a1.pk)
    atualizar_configuracao(mo.u.admin_a, mo.rede_a.pk, escola_pode_personalizar=True)
    m = modelo(mo, mo.u.gestor_a1, escola_id=mo.a1.pk)
    assert m.escola_id == mo.a1.pk
    publicar_modelo(mo.u.gestor_a1, m.pk)
    with pytest.raises(PermissionDenied):  # nem com a chave, a escola não mexe no da rede
        modelo(mo, mo.u.gestor_a1)
    with pytest.raises(Http404):  # gestor de outra escola da mesma rede não enxerga a escola
        modelo(mo, mo.gestor_a2, escola_id=mo.a1.pk)


def test_gestor_nao_altera_modelo_da_rede_nem_de_outra_escola(mo):
    atualizar_configuracao(mo.u.admin_a, mo.rede_a.pk, escola_pode_personalizar=True)
    da_rede = modelo(mo)
    for acao in (
        lambda: definir_criterios(mo.u.gestor_a1, da_rede.pk, CRIT),
        lambda: publicar_modelo(mo.u.gestor_a1, da_rede.pk),
    ):
        with pytest.raises(PermissionDenied):
            acao()
    da_escola = modelo(mo, escola_id=mo.a1.pk)
    with pytest.raises((Http404, PermissionDenied)):
        publicar_modelo(mo.gestor_a2, da_escola.pk)
    with pytest.raises(Http404):
        publicar_modelo(mo.u.gestor_b1, da_escola.pk)
    for mid in ("x", None, 99999):
        with pytest.raises(Http404):
            publicar_modelo(mo.u.admin_a, mid)


def test_desligar_a_chave_nao_apaga_modelo_existente_mas_bloqueia_novas_edicoes(mo):
    atualizar_configuracao(mo.u.admin_a, mo.rede_a.pk, escola_pode_personalizar=True)
    m = modelo(mo, mo.u.gestor_a1, escola_id=mo.a1.pk)
    atualizar_configuracao(mo.u.admin_a, mo.rede_a.pk, escola_pode_personalizar=False)
    with pytest.raises(PermissionDenied):
        publicar_modelo(mo.u.gestor_a1, m.pk)
    assert publicar_modelo(mo.u.admin_a, m.pk).estado == EstadoModelo.PUBLICADO


def test_superusuario_publica_com_marca_privilegiada(mo):
    m = modelo(mo)
    publicar_modelo(mo.u.superuser, m.pk)
    r = RegistroAuditoria.objects.get(acao="avaliacao.modelo_publicado")
    assert r.contexto["acesso_privilegiado"] is True


def test_auditoria_do_modelo_nao_guarda_nomes_de_alunos(mo):
    publicar_modelo(mo.u.admin_a, modelo(mo).pk)
    texto = str(list(RegistroAuditoria.objects.values_list("antes", "depois", "contexto")))
    assert "Fictício" not in texto


# --- Escolha do modelo aplicável (herança de escopo) -------------------------------------------


def pub(mo, **kw):
    return publicar_modelo(mo.u.admin_a, modelo(mo, **kw).pk)


def test_sem_modelo_publicado_nao_ha_aplicavel(mo):
    modelo(mo)  # rascunho não vale
    assert modelo_aplicavel(mo.g_mat) is None


def test_precedencia_disciplina_etapa_escola_rede(mo):
    atualizar_configuracao(mo.u.admin_a, mo.rede_a.pk, escola_pode_personalizar=True)
    rede = pub(mo, nome="rede")
    assert modelo_aplicavel(mo.g_mat) == rede
    escola = pub(mo, nome="escola", escola_id=mo.a1.pk)
    assert modelo_aplicavel(mo.g_mat) == escola
    etapa = pub(mo, nome="etapa", etapa_id=mo.etapa.pk)
    assert modelo_aplicavel(mo.g_mat) == etapa  # etapa > escola
    disc = pub(mo, nome="disc", disciplina_id=mo.mat.pk)
    assert modelo_aplicavel(mo.g_mat) == disc  # disciplina > etapa
    assert modelo_aplicavel(mo.g_por) == etapa  # outra disciplina não pega o da disciplina


def test_modelo_de_outra_escola_etapa_ano_ou_substituido_nao_se_aplica(mo):
    pub(mo, escola_id=mo.a2.pk)
    pub(mo, etapa_id=Etapa.objects.create(rede=mo.rede_a, nome="2º ano").pk)
    assert modelo_aplicavel(mo.g_mat) is None
    antigo = pub(mo, nome="v1")
    publicar_modelo(mo.u.admin_a, nova_versao(mo.u.admin_a, antigo.pk).pk)
    aplicavel = modelo_aplicavel(mo.g_mat)
    assert aplicavel.versao == 2 and aplicavel != antigo
    outra_grade = TurmaDisciplina.objects.create(turma=mo.t_a1_prox, disciplina=mo.mat)
    assert modelo_aplicavel(outra_grade) is None  # outro ano letivo


def test_modelo_de_outra_rede_nunca_se_aplica(mo):
    admin_b = Usuario.objects.create_user(email="admin.b2@exemplo.invalid")
    Vinculo.objects.create(usuario=admin_b, papel=Papel.ADMIN_REDE, rede=mo.rede_b)
    verificar(admin_b)
    m = criar_modelo(admin_b, mo.ano_b.pk, nome="B", modalidade="parecer")
    publicar_modelo(admin_b, m.pk)
    assert modelo_aplicavel(mo.g_mat) is None


# --- Concorrência (PostgreSQL) ------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(connection.vendor != "postgresql", reason="concorrência real só no PostgreSQL")
def test_criacao_simultanea_gera_versoes_distintas(mo):
    erros, ids = [], []

    def tarefa():
        try:
            ids.append(modelo(mo, nome="conc").versao)
        except Exception as exc:  # noqa: BLE001
            erros.append(exc)
        finally:
            connection.close()

    ts = [threading.Thread(target=tarefa) for _ in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not erros
    assert sorted(ids) == [1, 2, 3, 4, 5]


def test_precedencia_independe_da_ordem_de_criacao(mo):
    atualizar_configuracao(mo.u.admin_a, mo.rede_a.pk, escola_pode_personalizar=True)
    disc = pub(mo, nome="disc", disciplina_id=mo.mat.pk)
    etapa = pub(mo, nome="etapa", etapa_id=mo.etapa.pk)
    pub(mo, nome="escola", escola_id=mo.a1.pk)
    pub(mo, nome="rede")  # o mais genérico é o último criado
    assert modelo_aplicavel(mo.g_mat) == disc
    assert modelo_aplicavel(mo.g_por) == etapa


def test_chave_do_coordenador_nao_abre_para_outros_papeis(mo):
    atualizar_configuracao(mo.u.admin_a, mo.rede_a.pk, coordenador_pode_lancar=True)
    with pytest.raises(PermissionDenied):  # professor de outra disciplina continua barrado
        lancar_nota(mo.prof2, mo.g_mat.pk, mo.m_joao.pk, mo.p1.pk, 7)
    with pytest.raises(PermissionDenied):
        lancar_recuperacao(mo.prof2, mo.g_mat.pk, mo.m_joao.pk, 7)

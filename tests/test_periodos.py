"""Períodos letivos configuráveis (etapa A) e papel de coordenador."""

from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404

from apps.auditoria.models import RegistroAuditoria
from apps.estrutura_academica.models import AnoLetivo, PeriodoLetivo
from apps.estrutura_academica.services import ajustar_periodo, configurar_periodos
from apps.identidade import mfa
from apps.identidade.models import Usuario
from apps.instituicoes.models import Papel, Vinculo
from tests.helpers import verificar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def pr(_esc_base):  # noqa: F811
    p = SimpleNamespace(**vars(_esc_base))
    p.coord = Usuario.objects.create_user(email="coord.a1@exemplo.invalid")
    Vinculo.objects.create(usuario=p.coord, papel=Papel.COORDENADOR, rede=p.rede_a, escola=p.a1)
    verificar(p.coord)
    return p


def cfg(pr, quem, modelo, periodos=None, ano=None):
    return configurar_periodos(quem, (ano or pr.ano).pk, modelo, periodos)


# --- Modelos prontos -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("modelo", "quantidade", "rotulo"),
    [("bimestral", 4, "Bimestre"), ("trimestral", 3, "Trimestre"), ("semestral", 2, "Semestre")],
)
def test_modelos_prontos_cobrem_o_ano_sem_buracos(pr, modelo, quantidade, rotulo):
    periodos = cfg(pr, pr.u.admin_a, modelo)
    assert len(periodos) == quantidade
    assert [p.ordem for p in periodos] == list(range(1, quantidade + 1))
    assert periodos[0].nome == f"1º {rotulo}"
    assert periodos[0].inicio == pr.ano.inicio
    assert periodos[-1].fim == pr.ano.fim
    for a, b in zip(periodos, periodos[1:], strict=False):
        assert b.inicio == a.fim + timedelta(days=1)


def test_reconfigurar_substitui_e_audita_antes_e_depois(pr):
    cfg(pr, pr.u.admin_a, "trimestral")
    cfg(pr, pr.u.admin_a, "semestral")
    assert PeriodoLetivo.objects.filter(ano_letivo=pr.ano).count() == 2
    ultimo = RegistroAuditoria.objects.filter(acao="periodos.configurados").order_by("-id")[0]
    assert len(ultimo.antes["periodos"]) == 3
    assert ultimo.depois["modelo"] == "semestral"


def test_modelo_invalido_ou_pronto_com_periodos_informados(pr):
    for modelo in ("anual", "", None):
        with pytest.raises(ValidationError):
            cfg(pr, pr.u.admin_a, modelo)
    with pytest.raises(ValidationError):
        cfg(pr, pr.u.admin_a, "bimestral", [{"nome": "x"}])
    assert not PeriodoLetivo.objects.exists()


# --- Personalizado ---------------------------------------------------------------------------


def _p(nome, i, f, **extra):
    return {"nome": nome, "inicio": i, "fim": f, **extra}


OK = [
    _p("Etapa 1", date(2026, 2, 1), date(2026, 6, 30), prazo_lancamento=date(2026, 7, 5)),
    _p(
        "Etapa 2",
        date(2026, 8, 1),
        date(2026, 12, 15),
        recuperacao_inicio=date(2026, 12, 1),
        recuperacao_fim=date(2026, 12, 10),
        fechamento_previsto=date(2026, 12, 15),
    ),
]


def test_personalizado_valido_com_datas_operacionais(pr):
    periodos = cfg(pr, pr.u.admin_a, "personalizado", OK)
    assert [p.nome for p in periodos] == ["Etapa 1", "Etapa 2"]
    assert periodos[0].prazo_lancamento == date(2026, 7, 5)
    assert periodos[1].recuperacao_fim == date(2026, 12, 10)


@pytest.mark.parametrize(
    "periodos",
    [
        None,
        [],
        "x",
        [_p("a", date(2026, 2, 1), date(2026, 3, 1))] * 13,
        [_p("", date(2026, 2, 1), date(2026, 3, 1))],
        [_p("x" * 41, date(2026, 2, 1), date(2026, 3, 1))],
        [_p("a", date(2026, 3, 1), date(2026, 3, 1))],  # fim = início
        [_p("a", date(2026, 3, 2), date(2026, 3, 1))],  # fim antes
        [_p("a", date(2026, 1, 1), date(2026, 3, 1))],  # antes do ano
        [_p("a", date(2026, 2, 1), date(2027, 1, 1))],  # depois do ano
        [_p("a", date(2026, 2, 1), date(2026, 5, 1)), _p("b", date(2026, 5, 1), date(2026, 8, 1))],
        [_p("a", date(2026, 6, 1), date(2026, 8, 1)), _p("b", date(2026, 2, 1), date(2026, 5, 1))],
        [_p("a", "2026-02-01", "2026-03-01")],  # texto, não data
        [{"nome": "a", "inicio": date(2026, 2, 1), "fim": date(2026, 3, 1), "ordem": 9}],
        [_p("a", date(2026, 2, 1), date(2026, 3, 1), recuperacao_inicio=date(2026, 3, 2))],
        [
            _p(
                "a",
                date(2026, 2, 1),
                date(2026, 3, 1),
                recuperacao_inicio=date(2026, 3, 9),
                recuperacao_fim=date(2026, 3, 2),
            )
        ],
        [_p("a", date(2026, 2, 1), date(2026, 3, 1), prazo_lancamento=date(2026, 1, 1))],
        ["texto"],
    ],
)
def test_personalizado_invalido_nao_grava_nada(pr, periodos):
    cfg(pr, pr.u.admin_a, "trimestral")
    with pytest.raises(ValidationError):
        cfg(pr, pr.u.admin_a, "personalizado", periodos)
    assert PeriodoLetivo.objects.filter(ano_letivo=pr.ano).count() == 3  # config anterior intacta


# --- Autorização -----------------------------------------------------------------------------


def test_so_admin_da_rede_configura(pr):
    for quem in (pr.u.gestor_a1, pr.sec_a1, pr.u.prof_a1, pr.coord):
        with pytest.raises(PermissionDenied):
            cfg(pr, quem, "trimestral")
    assert not PeriodoLetivo.objects.exists()


@pytest.mark.parametrize("quem", ["gestor_b1", "sem_vinculo"])
def test_fora_da_rede_e_404(pr, quem):
    with pytest.raises(Http404):
        cfg(pr, verificar(getattr(pr.u, quem)), "trimestral")


def test_admin_de_outra_rede_nao_configura_ano_alheio(pr):
    admin_b = Usuario.objects.create_user(email="admin.b@exemplo.invalid")
    Vinculo.objects.create(usuario=admin_b, papel=Papel.ADMIN_REDE, rede=pr.rede_b)
    verificar(admin_b)
    with pytest.raises(Http404):
        cfg(pr, admin_b, "trimestral")
    cfg(pr, admin_b, "trimestral", ano=pr.ano_b)  # na própria rede funciona


def test_ids_hostis(pr):
    for valor in ("abc", None, 999999):
        with pytest.raises(Http404):
            configurar_periodos(pr.u.admin_a, valor, "trimestral")
        with pytest.raises(Http404):
            ajustar_periodo(pr.u.admin_a, valor, nome="x")


def test_superusuario_configura_e_fica_marcado(pr):
    cfg(pr, pr.u.superuser, "bimestral")
    r = RegistroAuditoria.objects.get(acao="periodos.configurados")
    assert r.contexto["acesso_privilegiado"] is True


def test_sem_mfa_verificado_nao_configura(pr):
    admin = Usuario.objects.get(pk=pr.u.admin_a.pk)
    with pytest.raises(Http404):
        cfg(pr, admin, "trimestral")


# --- Imutabilidade e ajuste ------------------------------------------------------------------


def test_com_notas_nao_troca_a_configuracao(_av):  # noqa: F811
    av = _av
    antes = list(PeriodoLetivo.objects.filter(ano_letivo=av.ano).values_list("pk", flat=True))
    from apps.avaliacao.services import lancar_nota

    lancar_nota(av.u.prof_a1, av.g_mat.pk, av.m_joao.pk, av.p1.pk, 7)
    with pytest.raises(ValidationError, match="notas"):
        configurar_periodos(av.u.admin_a, av.ano.pk, "bimestral")
    assert (
        list(PeriodoLetivo.objects.filter(ano_letivo=av.ano).values_list("pk", flat=True)) == antes
    )


def test_ajustar_com_notas_so_permite_datas_operacionais(_av):  # noqa: F811
    av = _av
    from apps.avaliacao.services import lancar_nota

    lancar_nota(av.u.prof_a1, av.g_mat.pk, av.m_joao.pk, av.p1.pk, 7)
    p = ajustar_periodo(av.u.admin_a, av.p1.pk, prazo_lancamento=date(2026, 6, 1))
    assert p.prazo_lancamento == date(2026, 6, 1)
    for campo in ({"nome": "Outro"}, {"fim": date(2026, 5, 10)}, {"inicio": date(2026, 2, 5)}):
        with pytest.raises(ValidationError):
            ajustar_periodo(av.u.admin_a, av.p1.pk, **campo)
    av.p1.refresh_from_db()
    assert av.p1.nome == "1º tri"
    assert RegistroAuditoria.objects.filter(acao="periodo.ajustado").count() == 1


def test_ajustar_sem_notas_valida_sobreposicao_e_limites(_av):  # noqa: F811
    av = _av
    p = ajustar_periodo(av.u.admin_a, av.p1.pk, nome="  Primeira   Etapa ", fim=date(2026, 5, 10))
    assert (p.nome, p.fim) == ("Primeira Etapa", date(2026, 5, 10))
    with pytest.raises(ValidationError):  # invade o 2º período
        ajustar_periodo(av.u.admin_a, av.p1.pk, fim=date(2026, 6, 30))
    with pytest.raises(ValidationError):  # fora do ano
        ajustar_periodo(av.u.admin_a, av.p1.pk, inicio=date(2025, 12, 1))
    for campos in ({}, {"ordem": 3}, {"ano_letivo": 1}):
        with pytest.raises(ValidationError):
            ajustar_periodo(av.u.admin_a, av.p1.pk, **campos)
    r = RegistroAuditoria.objects.get(acao="periodo.ajustado")
    assert r.antes["nome"] == "1º tri"
    assert r.depois["nome"] == "Primeira Etapa"


def test_ajustar_permissoes(_av):  # noqa: F811
    av = _av
    for quem in (av.u.gestor_a1, av.sec_a1, av.u.prof_a1):
        with pytest.raises(PermissionDenied):
            ajustar_periodo(quem, av.p1.pk, nome="x")
    with pytest.raises(Http404):
        ajustar_periodo(verificar(av.u.gestor_b1), av.p1.pk, nome="x")


# --- Banco -----------------------------------------------------------------------------------


def test_banco_impede_recuperacao_e_prazo_incoerentes(pr):
    cfg(pr, pr.u.admin_a, "trimestral")
    p = PeriodoLetivo.objects.filter(ano_letivo=pr.ano).first()
    for campos in (
        {"recuperacao_inicio": date(2026, 4, 1)},  # só um lado
        {"recuperacao_inicio": date(2026, 4, 9), "recuperacao_fim": date(2026, 4, 1)},
        {"prazo_lancamento": p.inicio - timedelta(days=1)},
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            PeriodoLetivo.objects.filter(pk=p.pk).update(**campos)


def test_modelo_recusa_periodo_fora_do_ano(pr):
    with pytest.raises(ValidationError):
        PeriodoLetivo(
            ano_letivo=pr.ano, ordem=1, nome="x", inicio=date(2025, 1, 1), fim=date(2025, 3, 1)
        ).save()


def test_anos_de_outra_rede_nao_se_misturam(pr):
    cfg(pr, pr.u.admin_a, "trimestral")
    cfg(pr, pr.u.superuser, "bimestral", ano=pr.ano_b)
    assert PeriodoLetivo.objects.filter(ano_letivo=pr.ano).count() == 3
    assert PeriodoLetivo.objects.filter(ano_letivo=pr.ano_b).count() == 4
    assert AnoLetivo.objects.count() >= 3


# --- Coordenador -----------------------------------------------------------------------------


def test_coordenador_exige_mfa_como_papel_administrativo(pr):
    assert mfa.exige_mfa(pr.coord)


def test_coordenador_nao_lanca_nem_matricula_nem_decide(_av):  # noqa: F811
    av = _av
    coord = Usuario.objects.create_user(email="coord2@exemplo.invalid")
    Vinculo.objects.create(usuario=coord, papel=Papel.COORDENADOR, rede=av.rede_a, escola=av.a1)
    verificar(coord)
    from apps.avaliacao.services import decidir_conselho, lancar_nota, lancar_recuperacao
    from apps.frequencia.services import registrar_frequencia
    from apps.matriculas.services import matricular
    from apps.responsaveis.services import vincular_responsavel

    with pytest.raises(PermissionDenied):
        lancar_nota(coord, av.g_mat.pk, av.m_joao.pk, av.p1.pk, 7)
    with pytest.raises(PermissionDenied):
        lancar_recuperacao(coord, av.g_mat.pk, av.m_joao.pk, 7)
    with pytest.raises(PermissionDenied):
        decidir_conselho(coord, av.g_mat.pk, av.m_joao.pk, "justificativa suficiente")
    with pytest.raises(PermissionDenied):
        registrar_frequencia(coord, av.g_mat.pk, date(2026, 3, 2), {av.m_joao.pk: "presente"})
    with pytest.raises(PermissionDenied):
        matricular(coord, av.joao.pk, av.t_a1_outra.pk)
    with pytest.raises(PermissionDenied):
        vincular_responsavel(coord, av.joao.pk, "Fulano", "mae")

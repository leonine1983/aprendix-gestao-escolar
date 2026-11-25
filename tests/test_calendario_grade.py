"""Calendário letivo e atribuição de professor à grade."""

from datetime import date
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404

from apps.auditoria.models import RegistroAuditoria
from apps.estrutura_academica.calendario import e_dia_letivo
from apps.estrutura_academica.models import (
    Disciplina,
    EventoCalendario,
    TipoEvento,
    TurmaDisciplina,
)
from apps.estrutura_academica.services import atribuir_professor, criar_evento
from apps.frequencia.services import registrar_frequencia
from apps.identidade.models import Usuario
from apps.instituicoes.models import Papel, Vinculo
from apps.matriculas.services import matricular
from tests.helpers import verificar
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db
SEG, SAB, DOM = date(2026, 3, 2), date(2026, 3, 7), date(2026, 3, 8)


@pytest.fixture
def cg(_esc_base):  # noqa: F811
    e = _esc_base
    c = SimpleNamespace(**vars(e))
    c.mat = Disciplina.objects.create(rede=e.rede_a, nome="Matemática")
    c.grade = TurmaDisciplina.objects.create(turma=e.t_a1, disciplina=c.mat)
    return c


# --- Dia letivo ------------------------------------------------------------------------------


def test_semana_padrao(cg):
    assert e_dia_letivo(cg.a1, SEG)
    assert not e_dia_letivo(cg.a1, SAB)
    assert not e_dia_letivo(cg.a1, DOM)


@pytest.mark.parametrize("tipo", [TipoEvento.FERIADO, TipoEvento.RECESSO])
def test_feriado_e_recesso_da_escola_so_valem_nela(cg, tipo):
    criar_evento(cg.u.gestor_a1, cg.a1.pk, SEG, tipo, "teste")
    assert not e_dia_letivo(cg.a1, SEG)
    assert e_dia_letivo(cg.a2, SEG)  # outra escola da mesma rede não é afetada
    assert e_dia_letivo(cg.b1, SEG)  # outra rede também não


def test_evento_da_rede_vale_para_todas_as_escolas_dela(cg):
    EventoCalendario.objects.create(rede=cg.rede_a, data=SEG, tipo=TipoEvento.FERIADO)
    assert not e_dia_letivo(cg.a1, SEG)
    assert not e_dia_letivo(cg.a2, SEG)
    assert e_dia_letivo(cg.b1, SEG)


def test_sabado_letivo_reabre_fim_de_semana_e_vence_feriado(cg):
    criar_evento(cg.u.gestor_a1, cg.a1.pk, SAB, TipoEvento.SABADO_LETIVO)
    assert e_dia_letivo(cg.a1, SAB)
    assert not e_dia_letivo(cg.a2, SAB)
    EventoCalendario.objects.create(rede=cg.rede_a, data=SEG, tipo=TipoEvento.FERIADO)
    criar_evento(cg.u.gestor_a1, cg.a1.pk, SEG, TipoEvento.SABADO_LETIVO)
    assert e_dia_letivo(cg.a1, SEG)


def test_criar_evento_permissoes_validacao_e_auditoria(cg):
    with pytest.raises(PermissionDenied):
        criar_evento(cg.sec_a1, cg.a1.pk, SEG, TipoEvento.FERIADO)
    with pytest.raises(PermissionDenied):
        criar_evento(cg.u.prof_a1, cg.a1.pk, SEG, TipoEvento.FERIADO)
    with pytest.raises(Http404):
        criar_evento(cg.gestor_a2, cg.a1.pk, SEG, TipoEvento.FERIADO)
    for tipo, data in [("outro", SEG), (TipoEvento.FERIADO, None)]:
        with pytest.raises(ValidationError):
            criar_evento(cg.u.gestor_a1, cg.a1.pk, data, tipo)
    assert not EventoCalendario.objects.exists()
    criar_evento(cg.u.gestor_a1, cg.a1.pk, SEG, TipoEvento.FERIADO, "  Dia   X ")
    assert EventoCalendario.objects.get().descricao == "Dia X"
    with pytest.raises(ValidationError):
        criar_evento(cg.u.gestor_a1, cg.a1.pk, SEG, TipoEvento.FERIADO)  # duplicado
    assert RegistroAuditoria.objects.filter(acao="calendario.evento_criado").count() == 1


def test_banco_impede_evento_de_rede_duplicado_e_escola_de_outra_rede(cg):
    EventoCalendario.objects.create(rede=cg.rede_a, data=SEG, tipo=TipoEvento.FERIADO)
    with pytest.raises(IntegrityError), transaction.atomic():
        EventoCalendario.objects.create(rede=cg.rede_a, data=SEG, tipo=TipoEvento.FERIADO)
    with pytest.raises(ValidationError):
        EventoCalendario.objects.create(
            rede=cg.rede_a, escola=cg.b1, data=DOM, tipo=TipoEvento.FERIADO
        )


# --- Frequência respeita o calendário --------------------------------------------------------


def _com_matricula(cg):
    cg.u.prof_a1.is_verified = lambda: True
    TurmaDisciplina.objects.filter(pk=cg.grade.pk).update(professor=cg.u.prof_a1)
    return matricular(cg.sec_a1, cg.joao.pk, cg.t_a1.pk, data_inicio=date(2026, 2, 2))


def test_frequencia_recusa_fim_de_semana_e_feriado(cg):
    m = _com_matricula(cg)
    for data in (SAB, DOM):
        with pytest.raises(ValidationError, match="dia letivo"):
            registrar_frequencia(cg.u.prof_a1, cg.grade.pk, data, {m.pk: "presente"})
    criar_evento(cg.u.gestor_a1, cg.a1.pk, SEG, TipoEvento.FERIADO)
    with pytest.raises(ValidationError, match="dia letivo"):
        registrar_frequencia(cg.u.prof_a1, cg.grade.pk, SEG, {m.pk: "presente"})


def test_frequencia_aceita_sabado_letivo(cg):
    m = _com_matricula(cg)
    criar_evento(cg.u.gestor_a1, cg.a1.pk, SAB, TipoEvento.SABADO_LETIVO)
    registrar_frequencia(cg.u.prof_a1, cg.grade.pk, SAB, {m.pk: "presente"})


# --- Atribuição de professor -----------------------------------------------------------------


def _prof(cg, email="novo.prof@exemplo.invalid", escola=None, papel=Papel.PROFESSOR):
    u = Usuario.objects.create_user(email=email)
    Vinculo.objects.create(usuario=u, papel=papel, rede=cg.rede_a, escola=escola or cg.a1)
    return u


def test_gestor_atribui_e_remove_professor_com_auditoria(cg):
    prof = _prof(cg)
    atribuir_professor(cg.u.gestor_a1, cg.grade.pk, prof.pk)
    cg.grade.refresh_from_db()
    assert cg.grade.professor_id == prof.pk
    atribuir_professor(cg.u.admin_a, cg.grade.pk, None)
    cg.grade.refresh_from_db()
    assert cg.grade.professor_id is None
    registros = RegistroAuditoria.objects.filter(acao="grade.professor_atribuido").order_by("id")
    assert [r.depois["professor_id"] for r in registros] == [prof.pk, None]
    assert registros[1].antes == {"professor_id": prof.pk}


def test_so_gestao_atribui(cg):
    prof = _prof(cg)
    for quem in (cg.sec_a1, cg.u.prof_a1):
        with pytest.raises(PermissionDenied):
            atribuir_professor(quem, cg.grade.pk, prof.pk)
    for quem in (cg.gestor_a2, verificar(cg.u.gestor_b1)):
        with pytest.raises(Http404):
            atribuir_professor(quem, cg.grade.pk, prof.pk)
    cg.grade.refresh_from_db()
    assert cg.grade.professor_id is None


@pytest.mark.parametrize("caso", ["outra_escola", "outro_papel", "sem_vinculo", "vencido", "lixo"])
def test_professor_sem_vinculo_valido_na_escola_e_recusado(cg, caso):
    if caso == "outra_escola":
        alvo = _prof(cg, escola=cg.a2).pk
    elif caso == "outro_papel":
        alvo = _prof(cg, papel=Papel.SECRETARIA).pk
    elif caso == "sem_vinculo":
        alvo = Usuario.objects.create_user(email="sv@exemplo.invalid").pk
    elif caso == "vencido":
        u = _prof(cg)
        Vinculo.objects.filter(usuario=u).update(inicio=date(2020, 1, 1), fim=date(2020, 2, 1))
        alvo = u.pk
    else:
        alvo = "1 OR 1=1"
    with pytest.raises(ValidationError):
        atribuir_professor(cg.u.gestor_a1, cg.grade.pk, alvo)
    cg.grade.refresh_from_db()
    assert cg.grade.professor_id is None
    assert not RegistroAuditoria.objects.filter(acao="grade.professor_atribuido").exists()


def test_professor_atribuido_passa_a_poder_lancar(cg):
    prof = _prof(cg)
    m = matricular(cg.sec_a1, cg.joao.pk, cg.t_a1.pk, data_inicio=date(2026, 2, 2))
    verificar(prof)
    with pytest.raises(PermissionDenied):
        registrar_frequencia(prof, cg.grade.pk, SEG, {m.pk: "presente"})
    atribuir_professor(cg.u.gestor_a1, cg.grade.pk, prof.pk)
    registrar_frequencia(prof, cg.grade.pk, SEG, {m.pk: "presente"})
    atribuir_professor(cg.u.gestor_a1, cg.grade.pk, None)
    with pytest.raises(PermissionDenied):
        registrar_frequencia(prof, cg.grade.pk, SEG, {m.pk: "falta"})


def test_grade_hostil_e_404(cg):
    for valor in ("abc", None, 999999):
        with pytest.raises(Http404):
            atribuir_professor(cg.u.gestor_a1, valor, None)

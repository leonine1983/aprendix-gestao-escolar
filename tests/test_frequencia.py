"""Grade e frequência: professor só no que é dele, matrículas vigentes, auditoria, concorrência."""

import threading
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection, transaction
from django.http import Http404

from apps.auditoria.models import RegistroAuditoria
from apps.estrutura_academica.models import Disciplina, TurmaDisciplina
from apps.frequencia.models import Aula, Frequencia
from apps.frequencia.services import registrar_frequencia
from apps.identidade.models import Usuario
from apps.instituicoes.models import Papel, Vinculo
from apps.matriculas.models import Matricula, Situacao
from apps.matriculas.services import encerrar_matricula, matricular
from tests.helpers import verificar
from tests.test_matriculas import esc as _esc_base  # noqa: F401  (reaproveita a fixture)

pytestmark = pytest.mark.django_db
SEGUNDA = date(2026, 3, 2)  # dentro do ano letivo e no passado (hoje é 2026-11-24 nos testes)


@pytest.fixture
def fq(_esc_base):  # noqa: F811
    e = _esc_base
    f = SimpleNamespace(**vars(e))
    f.mat = Disciplina.objects.create(rede=e.rede_a, nome="Matemática")
    f.por = Disciplina.objects.create(rede=e.rede_a, nome="Português")
    f.g_mat = TurmaDisciplina.objects.create(turma=e.t_a1, disciplina=f.mat, professor=e.u.prof_a1)
    f.g_por = TurmaDisciplina.objects.create(turma=e.t_a1, disciplina=f.por)  # sem professor
    f.prof2 = Usuario.objects.create_user(email="prof2.a1@exemplo.invalid")
    Vinculo.objects.create(usuario=f.prof2, papel=Papel.PROFESSOR, rede=e.rede_a, escola=e.a1)
    verificar(f.prof2)
    f.m_joao = matricular(e.sec_a1, e.joao.pk, e.t_a1.pk, data_inicio=date(2026, 2, 2))
    f.m_maria = matricular(e.sec_a1, e.maria.pk, e.t_a1.pk, data_inicio=date(2026, 2, 2))
    return f


def lancar(usuario, grade, marc, data=SEGUNDA, **kw):
    return registrar_frequencia(usuario, grade.pk, data, marc, **kw)


# --- Autorização -----------------------------------------------------------------------------


def test_professor_atribuido_lanca(fq):
    aula = lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: "presente", fq.m_maria.pk: "falta"})
    assert aula.registros.count() == 2
    assert aula.registros.get(matricula=fq.m_maria).situacao == "falta"


def test_professor_nao_atribuido_nao_lanca(fq):
    with pytest.raises(PermissionDenied):
        lancar(fq.prof2, fq.g_mat, {fq.m_joao.pk: "presente"})
    with pytest.raises(PermissionDenied):
        lancar(fq.u.prof_a1, fq.g_por, {fq.m_joao.pk: "presente"})  # sem professor atribuído
    assert not Frequencia.objects.exists()


@pytest.mark.parametrize("quem", ["sec_a1", "gestor_a1", "admin_a"])
def test_administracao_da_escola_lanca(fq, quem):
    usuario = fq.sec_a1 if quem == "sec_a1" else getattr(fq.u, quem)
    lancar(usuario, fq.g_por, {fq.m_joao.pk: "presente"})
    assert Frequencia.objects.count() == 1


@pytest.mark.parametrize("quem", ["gestor_a2", "gestor_b1", "sem_vinculo"])
def test_fora_do_escopo_e_404(fq, quem):
    usuario = fq.gestor_a2 if quem == "gestor_a2" else verificar(getattr(fq.u, quem))
    with pytest.raises(Http404):
        lancar(usuario, fq.g_mat, {fq.m_joao.pk: "presente"})
    assert not Frequencia.objects.exists()


def test_professor_com_vinculo_vencido_perde_o_acesso(fq):
    v = Vinculo.objects.get(usuario=fq.u.prof_a1)
    v.inicio = fq.hoje - timedelta(days=10)
    v.fim = fq.hoje - timedelta(days=1)
    v.save()
    with pytest.raises(Http404):
        lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: "presente"})


def test_atribuicao_sem_vinculo_de_professor_nao_basta(fq):
    """Estar atribuído na grade não vale sem vínculo vigente de professor na escola."""
    sem = Usuario.objects.create_user(email="sem.vinculo2@exemplo.invalid")
    TurmaDisciplina.objects.filter(pk=fq.g_por.pk).update(professor=sem)
    fq.g_por.refresh_from_db()
    with pytest.raises(Http404):
        lancar(verificar(sem), fq.g_por, {fq.m_joao.pk: "presente"})


def test_superusuario_lanca_e_e_marcado(fq):
    lancar(fq.u.superuser, fq.g_mat, {fq.m_joao.pk: "presente"})
    r = RegistroAuditoria.objects.get(acao="frequencia.registrada")
    assert r.contexto["acesso_privilegiado"] is True


@pytest.mark.parametrize("valor", ["abc", None, "9999999", "' OR 1=1"])
def test_id_de_grade_hostil_e_404(fq, valor):
    with pytest.raises(Http404):
        registrar_frequencia(fq.u.prof_a1, valor, SEGUNDA, {fq.m_joao.pk: "presente"})


# --- Validação -------------------------------------------------------------------------------


def test_matricula_de_outra_turma_recusa_tudo(fq):
    outra = matricular(
        fq.sec_a1, fq.maria.pk, fq.t_a1_prox.pk, data_inicio=date(2026, 2, 2)
    )  # outra turma, vigente na data: só o filtro por turma a barra
    with pytest.raises(ValidationError):
        lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: "falta", outra.pk: "presente"})
    assert not Frequencia.objects.exists()  # tudo ou nada
    assert not Aula.objects.exists()


def test_matricula_de_outra_rede_ou_inexistente_recusada(fq):
    with pytest.raises(ValidationError):
        lancar(fq.u.prof_a1, fq.g_mat, {999999: "presente"})
    with pytest.raises(ValidationError):
        lancar(fq.u.prof_a1, fq.g_mat, {"abc": "presente"})


@pytest.mark.parametrize("valor", ["ausente", "", None, "PRESENTE", 1])
def test_situacao_invalida(fq, valor):
    with pytest.raises(ValidationError):
        lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: valor})


@pytest.mark.parametrize("marc", [{}, None, [], "x", {str(i): "presente" for i in range(201)}])
def test_marcacoes_invalidas(fq, marc):
    with pytest.raises(ValidationError):
        lancar(fq.u.prof_a1, fq.g_mat, marc)


@pytest.mark.parametrize(
    "data", [None, date(2025, 12, 1), date(2027, 1, 1), date(2026, 12, 20), date(2999, 1, 1)]
)
def test_data_fora_do_ano_letivo_ou_futura(fq, data):
    with pytest.raises(ValidationError):
        lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: "presente"}, data=data)


def test_data_de_hoje_e_aceita_e_amanha_nao(fq, monkeypatch):
    # "Hoje" fixo (segunda-feira, dentro do ano letivo): o teste não depende
    # do dia em que a suíte roda nem pode virar um teste que não verifica nada.
    hoje = date(2026, 3, 2)
    monkeypatch.setattr(
        "apps.frequencia.services.timezone", SimpleNamespace(localdate=lambda: hoje)
    )
    assert fq.ano.inicio <= hoje <= fq.ano.fim
    lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: "presente"}, data=hoje)
    with pytest.raises(ValidationError, match="futura"):
        lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: "presente"}, data=hoje + timedelta(1))


@pytest.mark.parametrize("numero", [0, 21, -1, "1", None, True])
def test_numero_de_aula_invalido(fq, numero):
    with pytest.raises(ValidationError):
        lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: "presente"}, numero=numero)


def test_matricula_nao_vigente_na_data(fq):
    antes_da_matricula = date(2026, 2, 1)
    with pytest.raises(ValidationError):
        lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: "presente"}, data=antes_da_matricula)


def test_matricula_encerrada_nao_recebe_frequencia_depois_do_fim(fq):
    encerrar_matricula(fq.sec_a1, fq.m_joao.pk, Situacao.TRANSFERIDA, "mudou de escola")
    m = Matricula.objects.get(pk=fq.m_joao.pk)
    Matricula.objects.filter(pk=m.pk).update(data_fim=date(2026, 3, 10))
    lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: "presente"}, data=date(2026, 3, 9))
    with pytest.raises(ValidationError):
        lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: "presente"}, data=date(2026, 3, 11))


# --- Correção e auditoria --------------------------------------------------------------------


def test_corrigir_atualiza_e_audita_antes_e_depois(fq):
    lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: "falta"})
    lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: "justificada"})
    assert Frequencia.objects.get(matricula=fq.m_joao).situacao == "justificada"
    assert Aula.objects.count() == 1
    ultima = RegistroAuditoria.objects.filter(acao="frequencia.registrada").order_by("-id")[0]
    assert ultima.antes == {str(fq.m_joao.pk): "falta"}
    assert ultima.depois == {str(fq.m_joao.pk): "justificada"}
    assert ultima.escola_id == fq.a1.pk
    assert ultima.usuario_email == fq.u.prof_a1.email


def test_repetir_sem_mudanca_nao_gera_auditoria(fq):
    lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: "presente"})
    lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: "presente"})
    assert RegistroAuditoria.objects.filter(acao="frequencia.registrada").count() == 1


def test_auditoria_de_frequencia_nao_guarda_nomes(fq):
    lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: "falta"})
    r = RegistroAuditoria.objects.get(acao="frequencia.registrada")
    assert "João" not in f"{r.antes} {r.depois} {r.contexto}"


def test_aulas_distintas_no_mesmo_dia(fq):
    lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: "presente"}, numero=1)
    lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: "falta"}, numero=2)
    assert Aula.objects.count() == 2


# --- Grade e restrições de banco -------------------------------------------------------------


def test_disciplina_de_outra_rede_na_grade_e_recusada(fq):
    alheia = Disciplina.objects.create(rede=fq.rede_b, nome="Matemática")
    with pytest.raises(ValidationError):
        TurmaDisciplina.objects.create(turma=fq.t_a1, disciplina=alheia)


def test_banco_impede_duplicidades(fq):
    with pytest.raises(IntegrityError), transaction.atomic():
        TurmaDisciplina.objects.create(turma=fq.t_a1, disciplina=fq.mat)
    aula = lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: "presente"})
    with pytest.raises(IntegrityError), transaction.atomic():
        Frequencia.objects.create(aula=aula, matricula=fq.m_joao, situacao="falta")
    with pytest.raises(IntegrityError), transaction.atomic():
        Aula.objects.create(turma_disciplina=fq.g_mat, data=SEGUNDA, numero=1)


def test_nao_apaga_grade_ou_aula_com_registros(fq):
    from django.db.models import ProtectedError

    aula = lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: "presente"})
    with pytest.raises(ProtectedError):
        aula.delete()
    with pytest.raises(ProtectedError):
        fq.g_mat.delete()
    with pytest.raises(ProtectedError):
        fq.m_joao.delete()


# --- Concorrência (PostgreSQL) ---------------------------------------------------------------


@pytest.mark.skipif(connection.vendor != "postgresql", reason="concorrência real só no PostgreSQL")
@pytest.mark.django_db(transaction=True)
def test_lancamentos_simultaneos_nao_duplicam_nem_quebram(fq):
    resultados = []
    barreira = threading.Barrier(6)

    def tarefa(situacao):
        barreira.wait()
        try:
            lancar(fq.u.prof_a1, fq.g_mat, {fq.m_joao.pk: situacao, fq.m_maria.pk: situacao})
            resultados.append("ok")
        except ValidationError:
            resultados.append("recusado")  # conflito tratado
        except Exception as exc:  # noqa: BLE001
            resultados.append(f"erro: {exc!r}")
        finally:
            connection.close()

    fios = [
        threading.Thread(target=tarefa, args=(s,)) for s in ("presente", "falta", "justificada") * 2
    ]
    for f in fios:
        f.start()
    for f in fios:
        f.join()
    assert not [r for r in resultados if r.startswith("erro")], resultados
    assert Aula.objects.count() == 1
    assert Frequencia.objects.count() == 2
    # a situação final é uma só e igual para os dois (cada chamada grava os dois em bloco)
    assert Frequencia.objects.values("situacao").distinct().count() == 1


def test_data_depois_do_fim_do_ano_letivo_mesmo_no_passado(fq):
    """Isola a regra do ano letivo: matrícula vigente, data passada, mas fora do ano."""
    from apps.estrutura_academica.models import AnoLetivo, Turma

    ano = AnoLetivo.objects.create(
        rede=fq.rede_a, ano=2024, inicio=date(2024, 2, 1), fim=date(2024, 12, 15)
    )
    turma = Turma.objects.create(
        escola=fq.a1, ano_letivo=ano, etapa=fq.etapa, nome="Antiga", turno="matutino", vagas=5
    )
    grade = TurmaDisciplina.objects.create(turma=turma, disciplina=fq.mat, professor=fq.u.prof_a1)
    m = matricular(fq.sec_a1, fq.joao.pk, turma.pk, data_inicio=date(2024, 2, 1))
    lancar(fq.u.prof_a1, grade, {m.pk: "presente"}, data=date(2024, 6, 3))
    with pytest.raises(ValidationError):
        lancar(fq.u.prof_a1, grade, {m.pk: "presente"}, data=date(2025, 1, 10))
    with pytest.raises(ValidationError):
        lancar(fq.u.prof_a1, grade, {m.pk: "presente"}, data=date(2024, 1, 10))

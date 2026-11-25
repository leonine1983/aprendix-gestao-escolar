"""Notas, recuperação, conselho: autorização, validação, auditoria, concorrência."""

import threading
from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection, transaction
from django.http import Http404

from apps.auditoria.models import RegistroAuditoria
from apps.avaliacao.models import DecisaoConselho, Nota, NotaRecuperacao
from apps.avaliacao.regras import Resultado as R
from apps.avaliacao.services import (
    calcular_resultado,
    decidir_conselho,
    lancar_nota,
    lancar_recuperacao,
    resultado_da_matricula,
)
from apps.estrutura_academica.models import PeriodoLetivo
from apps.frequencia.services import registrar_frequencia
from apps.matriculas.models import Situacao
from apps.matriculas.services import encerrar_matricula, matricular
from tests.helpers import verificar
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def av(_fq):  # noqa: F811
    a = SimpleNamespace(**vars(_fq))
    a.p1 = PeriodoLetivo.objects.create(
        ano_letivo=a.ano, ordem=1, nome="1º tri", inicio=date(2026, 2, 1), fim=date(2026, 5, 15)
    )
    a.p2 = PeriodoLetivo.objects.create(
        ano_letivo=a.ano, ordem=2, nome="2º tri", inicio=date(2026, 5, 16), fim=date(2026, 8, 31)
    )
    a.p_outro_ano = PeriodoLetivo.objects.create(
        ano_letivo=a.ano_prox, ordem=1, nome="1º tri", inicio=date(2027, 2, 1), fim=date(2027, 5, 1)
    )
    return a


def nota(av, quem, valor, periodo=None, matricula=None, grade=None):
    return lancar_nota(
        quem, (grade or av.g_mat).pk, (matricula or av.m_joao).pk, (periodo or av.p1).pk, valor
    )


# --- Autorização -----------------------------------------------------------------------------


def test_professor_atribuido_lanca_nota(av):
    assert nota(av, av.u.prof_a1, "7.5").valor == D("7.50")


@pytest.mark.parametrize("quem", ["sec_a1", "gestor_a1", "admin_a"])
def test_administracao_lanca(av, quem):
    usuario = av.sec_a1 if quem == "sec_a1" else getattr(av.u, quem)
    nota(av, usuario, 8)


def test_outro_professor_e_disciplina_sem_professor_sao_recusados(av):
    with pytest.raises(PermissionDenied):
        nota(av, av.prof2, 7)
    with pytest.raises(PermissionDenied):
        nota(av, av.u.prof_a1, 7, grade=av.g_por)
    assert not Nota.objects.exists()


@pytest.mark.parametrize("quem", ["gestor_a2", "gestor_b1", "sem_vinculo"])
def test_fora_do_escopo_e_404(av, quem):
    usuario = av.gestor_a2 if quem == "gestor_a2" else verificar(getattr(av.u, quem))
    with pytest.raises(Http404):
        nota(av, usuario, 7)
    with pytest.raises(Http404):
        lancar_recuperacao(usuario, av.g_mat.pk, av.m_joao.pk, 7)
    with pytest.raises(Http404):
        decidir_conselho(usuario, av.g_mat.pk, av.m_joao.pk, "justificativa suficiente")
    with pytest.raises(Http404):
        resultado_da_matricula(usuario, av.m_joao.pk)


def test_superusuario_lanca_e_fica_marcado(av):
    nota(av, av.u.superuser, 7)
    assert RegistroAuditoria.objects.get(acao="nota.lancada").contexto["acesso_privilegiado"]


# --- Validação -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "valor", [-1, "10.01", 11, "abc", "", None, True, "1e2", "NaN", "Infinity", "7.555", "7,555"]
)
def test_valores_invalidos(av, valor):
    with pytest.raises(ValidationError):
        nota(av, av.u.prof_a1, valor)
    assert not Nota.objects.exists()


@pytest.mark.parametrize(
    ("entrada", "esperado"), [(0, "0.00"), (10, "10.00"), ("7,5", "7.50"), ("5", "5.00")]
)
def test_valores_validos(av, entrada, esperado):
    assert nota(av, av.u.prof_a1, entrada).valor == D(esperado)


def test_periodo_de_outro_ano_ou_inexistente(av):
    for periodo in (av.p_outro_ano.pk, 999999, "abc", None):
        with pytest.raises(ValidationError):
            lancar_nota(av.u.prof_a1, av.g_mat.pk, av.m_joao.pk, periodo, 7)


def test_matricula_de_outra_turma_inexistente_ou_encerrada(av):
    outra = matricular(av.sec_a1, av.beto.pk if False else av.maria.pk, av.t_a1_prox.pk)
    for matricula in (outra.pk, 999999, "abc"):
        with pytest.raises(ValidationError):
            lancar_nota(av.u.prof_a1, av.g_mat.pk, matricula, av.p1.pk, 7)
    encerrar_matricula(av.sec_a1, av.m_maria.pk, Situacao.TRANSFERIDA, "mudou de escola")
    with pytest.raises(ValidationError):
        nota(av, av.u.prof_a1, 7, matricula=av.m_maria)
    assert not Nota.objects.exists()


def test_corrigir_nota_audita_antes_e_depois_e_repetir_nao_audita(av):
    nota(av, av.u.prof_a1, 6)
    nota(av, av.u.prof_a1, 6)
    nota(av, av.u.prof_a1, 8)
    assert Nota.objects.count() == 1
    registros = list(RegistroAuditoria.objects.filter(acao="nota.lancada").order_by("id"))
    assert len(registros) == 2
    assert registros[1].antes == {"valor": "6.00"}
    assert registros[1].depois == {"valor": "8.00"}
    assert registros[1].contexto["periodo_id"] == av.p1.pk
    texto = " ".join(f"{r.antes}{r.depois}{r.contexto}" for r in registros)
    assert "João" not in texto


# --- Recuperação e conselho ------------------------------------------------------------------


def test_recuperacao_permissoes_e_validacao(av):
    lancar_recuperacao(av.u.prof_a1, av.g_mat.pk, av.m_joao.pk, "6")
    with pytest.raises(PermissionDenied):
        lancar_recuperacao(av.prof2, av.g_mat.pk, av.m_joao.pk, 6)
    with pytest.raises(ValidationError):
        lancar_recuperacao(av.u.prof_a1, av.g_mat.pk, av.m_joao.pk, 11)
    lancar_recuperacao(av.u.prof_a1, av.g_mat.pk, av.m_joao.pk, 7)
    assert NotaRecuperacao.objects.count() == 1
    assert RegistroAuditoria.objects.filter(acao="recuperacao.lancada").count() == 2


def test_conselho_so_gestao_com_justificativa(av):
    nota(av, av.u.prof_a1, 3)
    for quem in (av.sec_a1, av.u.prof_a1):
        with pytest.raises(PermissionDenied):
            decidir_conselho(quem, av.g_mat.pk, av.m_joao.pk, "justificativa suficiente")
    for texto in ("", "curta", "x" * 501, None):
        with pytest.raises(ValidationError):
            decidir_conselho(av.u.gestor_a1, av.g_mat.pk, av.m_joao.pk, texto)
    assert not DecisaoConselho.objects.exists()
    decidir_conselho(av.u.gestor_a1, av.g_mat.pk, av.m_joao.pk, "Evolução ao longo do ano")
    r = RegistroAuditoria.objects.get(acao="conselho.aprovacao")
    assert r.contexto["justificativa"] == "Evolução ao longo do ano"
    with pytest.raises(ValidationError):
        decidir_conselho(av.u.admin_a, av.g_mat.pk, av.m_joao.pk, "outra justificativa longa")


def test_conselho_nao_decide_quando_ja_aprovado_ou_sem_notas(av):
    with pytest.raises(ValidationError):
        decidir_conselho(av.u.gestor_a1, av.g_mat.pk, av.m_joao.pk, "justificativa suficiente")
    nota(av, av.u.prof_a1, 9)
    with pytest.raises(ValidationError):
        decidir_conselho(av.u.gestor_a1, av.g_mat.pk, av.m_joao.pk, "justificativa suficiente")


# --- Resultado integrado ---------------------------------------------------------------------


def test_resultado_integrado_notas_recuperacao_conselho(av):
    nota(av, av.u.prof_a1, 4, av.p1)
    nota(av, av.u.prof_a1, 5, av.p2)
    r = calcular_resultado(av.m_joao, av.g_mat)
    assert (r["media_final"], r["resultado"]) == (D("4.50"), R.ABAIXO_DA_MEDIA)
    lancar_recuperacao(av.u.prof_a1, av.g_mat.pk, av.m_joao.pk, 3)
    assert calcular_resultado(av.m_joao, av.g_mat)["resultado"] == R.REPROVADO_RECUPERACAO
    decidir_conselho(av.u.gestor_a1, av.g_mat.pk, av.m_joao.pk, "Decisão do conselho de classe")
    r = calcular_resultado(av.m_joao, av.g_mat)
    assert (r["media_final"], r["resultado"]) == (D("4.50"), R.APROVADO_CONSELHO)
    lancar_recuperacao(av.u.prof_a1, av.g_mat.pk, av.m_joao.pk, 8)
    r = calcular_resultado(av.m_joao, av.g_mat)
    assert (r["media_final"], r["resultado"]) == (D("8.00"), R.APROVADO_RECUPERACAO)


def test_faltas_vem_da_frequencia_e_justificada_nao_conta(av):
    av.g_mat.carga_horaria_anual = 8
    av.g_mat.save()
    datas = [date(2026, 3, d) for d in (2, 3, 4, 5)]
    nota(av, av.u.prof_a1, 9)
    for i, d in enumerate(datas):
        situacao = "falta" if i < 1 else "justificada"
        registrar_frequencia(av.u.prof_a1, av.g_mat.pk, d, {av.m_joao.pk: situacao})
    r = calcular_resultado(av.m_joao, av.g_mat)
    assert (r["faltas"], r["resultado"]) == (1, R.APROVADO)  # 1 de 8 = 12,5%
    registrar_frequencia(av.u.prof_a1, av.g_mat.pk, date(2026, 3, 6), {av.m_joao.pk: "falta"})
    r = calcular_resultado(av.m_joao, av.g_mat)
    assert (r["faltas"], r["resultado"]) == (2, R.REPROVADO_FALTAS)  # 2 de 8 = 25%


def test_resultado_da_matricula_lista_disciplinas_e_respeita_escopo(av):
    nota(av, av.u.prof_a1, 7)
    res = resultado_da_matricula(av.u.gestor_a1, av.m_joao.pk)
    assert set(res) == {"Matemática", "Português"}
    assert res["Matemática"]["resultado"] == R.APROVADO
    assert res["Português"]["resultado"] == R.SEM_NOTAS
    with pytest.raises(Http404):
        resultado_da_matricula(av.gestor_a2, av.m_joao.pk)


# --- Restrições de banco ---------------------------------------------------------------------


def test_banco_impede_nota_fora_da_faixa_e_duplicada(av):
    n = nota(av, av.u.prof_a1, 7)
    with pytest.raises(IntegrityError), transaction.atomic():
        Nota.objects.filter(pk=n.pk).update(valor=D("10.50"))
    with pytest.raises(IntegrityError), transaction.atomic():
        Nota.objects.create(
            matricula=av.m_joao, turma_disciplina=av.g_mat, periodo=av.p1, valor=D("1")
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        NotaRecuperacao.objects.create(
            matricula=av.m_joao, turma_disciplina=av.g_mat, valor=D("-1")
        )


def test_model_recusa_vinculos_incoerentes(av):
    with pytest.raises(ValidationError):  # período de outro ano
        Nota(
            matricula=av.m_joao, turma_disciplina=av.g_mat, periodo=av.p_outro_ano, valor=D("5")
        ).save()
    outra = matricular(av.sec_a1, av.maria.pk, av.t_a1_prox.pk, data_inicio=date(2026, 2, 2))
    with pytest.raises(ValidationError):  # matrícula de outra turma
        Nota(matricula=outra, turma_disciplina=av.g_mat, periodo=av.p1, valor=D("5")).save()


def test_banco_impede_periodos_invalidos(av):
    with pytest.raises(IntegrityError), transaction.atomic():
        PeriodoLetivo.objects.create(
            ano_letivo=av.ano, ordem=1, nome="dup", inicio=date(2026, 9, 1), fim=date(2026, 10, 1)
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        PeriodoLetivo.objects.create(
            ano_letivo=av.ano, ordem=9, nome="inv", inicio=date(2026, 9, 1), fim=date(2026, 9, 1)
        )


def test_nao_apaga_periodo_com_notas(av):
    from django.db.models import ProtectedError

    nota(av, av.u.prof_a1, 7)
    with pytest.raises(ProtectedError):
        av.p1.delete()


# --- Concorrência (PostgreSQL) ---------------------------------------------------------------


@pytest.mark.skipif(connection.vendor != "postgresql", reason="concorrência real só no PostgreSQL")
@pytest.mark.django_db(transaction=True)
def test_lancamentos_simultaneos_deixam_uma_nota_e_auditoria_coerente(av):
    resultados = []
    barreira = threading.Barrier(6)

    def tarefa(valor):
        barreira.wait()
        try:
            nota(av, av.u.prof_a1, valor)
            resultados.append("ok")
        except ValidationError:
            resultados.append("recusado")
        except Exception as exc:  # noqa: BLE001
            resultados.append(f"erro: {exc!r}")
        finally:
            connection.close()

    fios = [threading.Thread(target=tarefa, args=(v,)) for v in (5, 6, 7, 8, 9, 10)]
    for f in fios:
        f.start()
    for f in fios:
        f.join()
    assert not [r for r in resultados if r.startswith("erro")], resultados
    assert Nota.objects.count() == 1
    final = Nota.objects.get().valor
    ultimo = RegistroAuditoria.objects.filter(acao="nota.lancada").order_by("-id").first()
    assert ultimo.depois == {"valor": str(final)}

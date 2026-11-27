"""Etapa E: fechamento de período e ano, prazo, resultado final e reabertura."""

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
    criar_modelo,
    publicar_modelo,
)
from apps.avaliacao.fechamento import (
    fechar_ano,
    fechar_periodo,
    pendencias_do_periodo,
    reabrir_ano,
    reabrir_periodo,
    resultado_final,
)
from apps.avaliacao.lancamento import (
    criar_avaliacao,
    excluir_avaliacao,
    lancar_notas_avaliacao,
)
from apps.avaliacao.models import FechamentoPeriodo, ResultadoFinal
from apps.avaliacao.services import (
    decidir_conselho,
    lancar_nota,
    lancar_recuperacao,
)
from apps.identidade.models import Usuario
from apps.instituicoes.models import Papel, Vinculo
from apps.matriculas.services import encerrar_matricula
from tests.helpers import verificar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db

JUST = "justificativa suficiente para o teste"


@pytest.fixture
def fc(_av):  # noqa: F811
    f = SimpleNamespace(**vars(_av))
    f.g_por.professor = f.u.prof_a1
    f.g_por.save()
    f.gestor = f.u.gestor_a1
    return f


def notas_basicas(fc, joao=(8, 7), maria=(6, 9)):
    for m, (mat, por) in ((fc.m_joao, joao), (fc.m_maria, maria)):
        lancar_nota(fc.u.prof_a1, fc.g_mat.pk, m.pk, fc.p1.pk, mat)
        lancar_nota(fc.u.prof_a1, fc.g_por.pk, m.pk, fc.p1.pk, por)


def fechar_tudo(fc):
    fechar_periodo(fc.gestor, fc.t_a1.pk, fc.p1.pk)
    fechar_periodo(fc.gestor, fc.t_a1.pk, fc.p2.pk, permitir_pendencias=True)


# --- Período ----------------------------------------------------------------------------------


def test_fechar_periodo_bloqueia_todos_os_caminhos_de_lancamento(fc):
    notas_basicas(fc)
    fechar_periodo(fc.gestor, fc.t_a1.pk, fc.p1.pk)
    with pytest.raises(ValidationError, match="fechado"):
        lancar_nota(fc.u.prof_a1, fc.g_mat.pk, fc.m_joao.pk, fc.p1.pk, 1)
    with pytest.raises(ValidationError, match="fechado"):  # nem a gestão
        lancar_nota(fc.gestor, fc.g_mat.pk, fc.m_joao.pk, fc.p1.pk, 1)
    lancar_nota(fc.u.prof_a1, fc.g_mat.pk, fc.m_joao.pk, fc.p2.pk, 5)  # outro período segue aberto


def test_fechado_bloqueia_avaliacao_por_criterio(fc):
    m = criar_modelo(
        fc.u.admin_a,
        fc.ano.pk,
        nome="C",
        modalidade="nota_numerica",
        criterios=[{"nome": "Tudo", "pontuacao_maxima": "10"}],
    )
    m = publicar_modelo(fc.u.admin_a, m.pk)
    crit = m.criterios.first()
    a = criar_avaliacao(fc.u.prof_a1, fc.g_mat.pk, fc.p1.pk, crit.pk, "P1", 5)
    b = criar_avaliacao(fc.u.prof_a1, fc.g_mat.pk, fc.p1.pk, crit.pk, "P2", 5)
    lancar_notas_avaliacao(fc.u.prof_a1, a.pk, {fc.m_joao.pk: 4})
    fechar_periodo(fc.gestor, fc.t_a1.pk, fc.p1.pk, permitir_pendencias=True)
    with pytest.raises(ValidationError, match="fechado"):
        lancar_notas_avaliacao(fc.u.prof_a1, a.pk, {fc.m_joao.pk: 5})
    with pytest.raises(ValidationError, match="fechado"):
        criar_avaliacao(fc.u.prof_a1, fc.g_mat.pk, fc.p1.pk, crit.pk, "P3", 0.5)
    with pytest.raises(ValidationError, match="fechado"):
        excluir_avaliacao(fc.u.prof_a1, b.pk)
    reabrir_periodo(fc.gestor, fc.t_a1.pk, fc.p1.pk, JUST)
    lancar_notas_avaliacao(fc.u.prof_a1, a.pk, {fc.m_joao.pk: 5})


def test_fechamento_vale_so_para_a_turma(fc):
    from datetime import date

    from apps.estrutura_academica.models import TurmaDisciplina
    from apps.estudantes.models import Estudante
    from apps.matriculas.services import matricular

    paulo = Estudante.objects.create(
        rede=fc.rede_a,
        escola_cadastro=fc.a1,
        nome_completo="Paulo Fictício",
        data_nascimento=date(2015, 1, 1),
    )
    m = matricular(fc.sec_a1, paulo.pk, fc.t_a1_outra.pk)
    g = TurmaDisciplina.objects.create(
        turma=fc.t_a1_outra, disciplina=fc.mat, professor=fc.u.prof_a1
    )
    fechar_periodo(fc.gestor, fc.t_a1.pk, fc.p1.pk, permitir_pendencias=True)
    assert lancar_nota(fc.u.prof_a1, g.pk, m.pk, fc.p1.pk, 7).valor == 7  # outra turma segue aberta
    with pytest.raises(ValidationError, match="fechado"):
        lancar_nota(fc.u.prof_a1, fc.g_mat.pk, fc.m_joao.pk, fc.p1.pk, 7)


def test_pendencias_impedem_fechar_sem_confirmacao(fc):
    lancar_nota(fc.u.prof_a1, fc.g_mat.pk, fc.m_joao.pk, fc.p1.pk, 8)
    assert len(pendencias_do_periodo(fc.t_a1, fc.p1)) == 3  # 2 alunos x 2 disciplinas - 1
    with pytest.raises(ValidationError, match="sem lançamento"):
        fechar_periodo(fc.gestor, fc.t_a1.pk, fc.p1.pk)
    assert not FechamentoPeriodo.objects.exists()
    fechar_periodo(fc.gestor, fc.t_a1.pk, fc.p1.pk, permitir_pendencias=True)
    r = RegistroAuditoria.objects.get(acao="periodo.fechado")
    assert r.contexto["pendencias"] == 3 and r.antes == {"estado": "aberto"}


def test_fechar_duas_vezes_e_reabrir_o_que_nao_esta_fechado(fc):
    notas_basicas(fc)
    fechar_periodo(fc.gestor, fc.t_a1.pk, fc.p1.pk)
    with pytest.raises(ValidationError, match="já está fechado"):
        fechar_periodo(fc.gestor, fc.t_a1.pk, fc.p1.pk)
    with pytest.raises(ValidationError, match="não está fechado"):
        reabrir_periodo(fc.gestor, fc.t_a1.pk, fc.p2.pk, JUST)


def test_reabrir_periodo_exige_justificativa_e_audita(fc):
    notas_basicas(fc)
    fechar_periodo(fc.gestor, fc.t_a1.pk, fc.p1.pk)
    for ruim in (None, "", "curta", "x" * 501):
        with pytest.raises(ValidationError):
            reabrir_periodo(fc.gestor, fc.t_a1.pk, fc.p1.pk, ruim)
    reabrir_periodo(fc.gestor, fc.t_a1.pk, fc.p1.pk, JUST)
    r = RegistroAuditoria.objects.get(acao="periodo.reaberto")
    assert r.contexto["justificativa"] == JUST and r.depois == {"estado": "aberto"}
    lancar_nota(fc.u.prof_a1, fc.g_mat.pk, fc.m_joao.pk, fc.p1.pk, 9)
    fechar_periodo(fc.gestor, fc.t_a1.pk, fc.p1.pk)  # pode fechar de novo
    assert FechamentoPeriodo.objects.get(turma=fc.t_a1, periodo=fc.p1).estado == "fechado"


def test_periodo_de_outro_ano_ou_invalido(fc):
    for pid in (fc.p_outro_ano.pk, 999999, "x", None):
        with pytest.raises(ValidationError):
            fechar_periodo(fc.gestor, fc.t_a1.pk, pid, permitir_pendencias=True)


# --- Prazo --------------------------------------------------------------------------------------


def test_prazo_vencido_so_a_gestao_lanca(fc):
    fc.p1.prazo_lancamento = timezone.localdate() - timedelta(days=1)
    fc.p1.save()
    with pytest.raises(ValidationError, match="prazo"):
        lancar_nota(fc.u.prof_a1, fc.g_mat.pk, fc.m_joao.pk, fc.p1.pk, 7)
    with pytest.raises(ValidationError, match="prazo"):
        lancar_nota(fc.sec_a1, fc.g_mat.pk, fc.m_joao.pk, fc.p1.pk, 7)
    assert lancar_nota(fc.gestor, fc.g_mat.pk, fc.m_joao.pk, fc.p1.pk, 7).valor == 7
    assert lancar_nota(fc.u.admin_a, fc.g_mat.pk, fc.m_maria.pk, fc.p1.pk, 7).valor == 7
    lancar_nota(fc.u.prof_a1, fc.g_mat.pk, fc.m_joao.pk, fc.p2.pk, 7)  # outro período sem prazo


def test_prazo_no_proprio_dia_ainda_vale_e_coordenador_nao_fura(fc):
    fc.p1.prazo_lancamento = timezone.localdate()
    fc.p1.save()
    lancar_nota(fc.u.prof_a1, fc.g_mat.pk, fc.m_joao.pk, fc.p1.pk, 7)
    fc.p1.prazo_lancamento = timezone.localdate() - timedelta(days=1)
    fc.p1.save()
    coord = Usuario.objects.create_user(email="coord.fe@exemplo.invalid")
    Vinculo.objects.create(usuario=coord, papel=Papel.COORDENADOR, rede=fc.rede_a, escola=fc.a1)
    verificar(coord)
    atualizar_configuracao(fc.u.admin_a, fc.rede_a.pk, coordenador_pode_lancar=True)
    with pytest.raises(ValidationError, match="prazo"):
        lancar_nota(coord, fc.g_mat.pk, fc.m_joao.pk, fc.p1.pk, 8)


# --- Autorização --------------------------------------------------------------------------------


def test_so_a_gestao_fecha_e_reabre(fc):
    notas_basicas(fc)
    for quem in (fc.u.prof_a1, fc.sec_a1):
        with pytest.raises(PermissionDenied):
            fechar_periodo(quem, fc.t_a1.pk, fc.p1.pk)
        with pytest.raises(PermissionDenied):
            fechar_ano(quem, fc.t_a1.pk)
    fechar_periodo(fc.u.admin_a, fc.t_a1.pk, fc.p1.pk)
    for quem in (fc.u.prof_a1, fc.sec_a1):
        with pytest.raises(PermissionDenied):
            reabrir_periodo(quem, fc.t_a1.pk, fc.p1.pk, JUST)
        with pytest.raises(PermissionDenied):
            reabrir_ano(quem, fc.t_a1.pk, JUST)


def test_fora_do_escopo_e_404_e_ids_hostis(fc):
    for quem in (fc.u.gestor_b1, fc.gestor_a2):
        with pytest.raises(Http404):
            fechar_periodo(quem, fc.t_a1.pk, fc.p1.pk, permitir_pendencias=True)
        with pytest.raises(Http404):
            fechar_ano(quem, fc.t_a1.pk)
        with pytest.raises(Http404):
            reabrir_ano(quem, fc.t_a1.pk, JUST)
        with pytest.raises(Http404):
            resultado_final(quem, fc.m_joao.pk)
    for tid in ("x", None, 999999):
        with pytest.raises(Http404):
            fechar_ano(fc.gestor, tid)
    assert not FechamentoPeriodo.objects.exists()


def test_superusuario_fecha_com_marca_privilegiada(fc):
    notas_basicas(fc)
    fechar_periodo(fc.u.superuser, fc.t_a1.pk, fc.p1.pk)
    r = RegistroAuditoria.objects.get(acao="periodo.fechado")
    assert r.contexto["acesso_privilegiado"] is True


# --- Ano e resultado final ----------------------------------------------------------------------


def test_ano_exige_todos_os_periodos_fechados(fc):
    notas_basicas(fc)
    with pytest.raises(ValidationError, match="Feche todos"):
        fechar_ano(fc.gestor, fc.t_a1.pk)
    fechar_periodo(fc.gestor, fc.t_a1.pk, fc.p1.pk)
    with pytest.raises(ValidationError, match="Feche todos"):
        fechar_ano(fc.gestor, fc.t_a1.pk)
    assert not ResultadoFinal.objects.exists()


def test_ano_recusa_matricula_com_disciplina_sem_nota_e_nao_grava_nada(fc):
    lancar_nota(fc.u.prof_a1, fc.g_mat.pk, fc.m_joao.pk, fc.p1.pk, 8)  # falta português e Maria
    fechar_periodo(fc.gestor, fc.t_a1.pk, fc.p1.pk, permitir_pendencias=True)
    fechar_periodo(fc.gestor, fc.t_a1.pk, fc.p2.pk, permitir_pendencias=True)
    with pytest.raises(ValidationError, match="sem nota") as exc:
        fechar_ano(fc.gestor, fc.t_a1.pk)
    assert str(fc.m_maria.pk) in str(exc.value) and "Fictíci" not in str(exc.value)
    assert not ResultadoFinal.objects.exists()


def test_fechar_ano_grava_resultados_e_audita_sem_nomes(fc):
    notas_basicas(fc, joao=(8, 7), maria=(3, 9))
    fechar_tudo(fc)
    contagem = fechar_ano(fc.gestor, fc.t_a1.pk)
    assert contagem == {"aprovado": 1, "reprovado": 1}
    rj = resultado_final(fc.gestor, fc.m_joao.pk)
    assert rj.situacao == "aprovado" and set(rj.disciplinas) == {"Matemática", "Português"}
    assert rj.disciplinas["Matemática"]["media_final"] == "8.00"
    assert rj.disciplinas["Matemática"]["explicacao"][0]["passo"] == "media_periodos"
    assert resultado_final(fc.gestor, fc.m_maria.pk).situacao == "reprovado"
    log = RegistroAuditoria.objects.get(acao="ano.fechado")
    assert log.depois["resultados"] == {
        str(fc.m_joao.pk): "aprovado",
        str(fc.m_maria.pk): "reprovado",
    }
    assert "Fictíci" not in str(log.depois) + str(log.contexto)


def test_ano_com_dependencia_e_conselho(fc):
    atualizar_configuracao(
        fc.u.admin_a, fc.rede_a.pk, dependencia_habilitada=True, dependencia_max_disciplinas=1
    )
    notas_basicas(fc, joao=(8, 3), maria=(3, 3))  # Maria reprova em 2 (acima do máximo)
    decidir_conselho(fc.gestor, fc.g_por.pk, fc.m_maria.pk, JUST)  # conselho aprova a 2ª
    fechar_tudo(fc)
    fechar_ano(fc.gestor, fc.t_a1.pk)
    assert resultado_final(fc.gestor, fc.m_joao.pk).situacao == "aprovado_dependencia"
    assert resultado_final(fc.gestor, fc.m_maria.pk).situacao == "aprovado_dependencia"


def test_ano_aprovado_pelo_conselho(fc):
    notas_basicas(fc, joao=(4, 7), maria=(6, 9))
    decidir_conselho(fc.gestor, fc.g_mat.pk, fc.m_joao.pk, JUST)
    fechar_tudo(fc)
    fechar_ano(fc.gestor, fc.t_a1.pk)
    assert resultado_final(fc.gestor, fc.m_joao.pk).situacao == "aprovado_conselho"


def test_transferido_e_evadido_so_com_declaracao_explicita(fc):
    notas_basicas(fc)
    encerrar_matricula(fc.sec_a1, fc.m_maria.pk, "cancelada", "desistiu da vaga")
    fechar_tudo(fc)
    with pytest.raises(ValidationError, match="canceladas"):
        fechar_ano(fc.gestor, fc.t_a1.pk, evadidos=[fc.m_joao.pk])
    with pytest.raises(ValidationError, match="inválida"):
        fechar_ano(fc.gestor, fc.t_a1.pk, evadidos=["x"])
    assert not ResultadoFinal.objects.exists()
    fechar_ano(fc.gestor, fc.t_a1.pk)  # cancelada sem declaração: sem resultado
    assert not ResultadoFinal.objects.filter(matricula=fc.m_maria).exists()
    reabrir_ano(fc.gestor, fc.t_a1.pk, JUST)
    fechar_ano(fc.gestor, fc.t_a1.pk, evadidos=[fc.m_maria.pk])
    assert resultado_final(fc.gestor, fc.m_maria.pk).situacao == "evadido"


def test_matricula_transferida_vira_transferido(fc):
    notas_basicas(fc)
    encerrar_matricula(fc.sec_a1, fc.m_maria.pk, "transferida", "mudou de cidade")
    fechar_tudo(fc)
    fechar_ano(fc.gestor, fc.t_a1.pk)
    assert resultado_final(fc.gestor, fc.m_maria.pk).situacao == "transferido"


def test_fechar_ano_duas_vezes(fc):
    notas_basicas(fc)
    fechar_tudo(fc)
    fechar_ano(fc.gestor, fc.t_a1.pk)
    with pytest.raises(ValidationError, match="já está fechado"):
        fechar_ano(fc.gestor, fc.t_a1.pk)
    assert ResultadoFinal.objects.count() == 2


def test_ano_fechado_trava_recuperacao_conselho_e_periodos(fc):
    notas_basicas(fc, joao=(3, 7))
    fechar_tudo(fc)
    decidir_conselho(fc.gestor, fc.g_mat.pk, fc.m_joao.pk, JUST)  # antes do ano fechar
    fechar_ano(fc.gestor, fc.t_a1.pk, evadidos=[])
    with pytest.raises(ValidationError, match="ano"):
        lancar_recuperacao(fc.u.prof_a1, fc.g_mat.pk, fc.m_joao.pk, 9)
    with pytest.raises(ValidationError, match="ano"):
        decidir_conselho(fc.gestor, fc.g_por.pk, fc.m_joao.pk, JUST)
    with pytest.raises(ValidationError, match="ano da turma está fechado"):
        reabrir_periodo(fc.gestor, fc.t_a1.pk, fc.p1.pk, JUST)
    with pytest.raises(ValidationError, match="já está fechado"):
        fechar_periodo(fc.gestor, fc.t_a1.pk, fc.p1.pk)


def test_reabrir_ano_remove_resultados_audita_o_anterior_e_libera_correcao(fc):
    notas_basicas(fc, joao=(3, 7))
    fechar_tudo(fc)
    fechar_ano(fc.gestor, fc.t_a1.pk)
    with pytest.raises(ValidationError):
        reabrir_ano(fc.gestor, fc.t_a1.pk, "curta")
    reabrir_ano(fc.gestor, fc.t_a1.pk, JUST)
    assert not ResultadoFinal.objects.exists()
    r = RegistroAuditoria.objects.get(acao="ano.reaberto")
    assert r.antes["resultados"][str(fc.m_joao.pk)] == "reprovado"
    assert r.contexto["justificativa"] == JUST
    with pytest.raises(ValidationError, match="não está fechado"):
        reabrir_ano(fc.gestor, fc.t_a1.pk, JUST)
    lancar_recuperacao(fc.u.prof_a1, fc.g_mat.pk, fc.m_joao.pk, 9)  # volta a aceitar
    reabrir_periodo(fc.gestor, fc.t_a1.pk, fc.p1.pk, JUST)
    lancar_nota(fc.u.prof_a1, fc.g_mat.pk, fc.m_joao.pk, fc.p1.pk, 6)


def test_resultado_final_e_imutavel_e_coerente(fc):
    notas_basicas(fc)
    fechar_tudo(fc)
    fechar_ano(fc.gestor, fc.t_a1.pk)
    r = ResultadoFinal.objects.get(matricula=fc.m_joao)
    r.situacao = "reprovado"
    with pytest.raises(ValidationError):
        r.save()
    with pytest.raises(IntegrityError), transaction.atomic():
        ResultadoFinal.objects.filter(pk=r.pk).update(situacao="qualquer")
    with pytest.raises(IntegrityError), transaction.atomic():
        FechamentoPeriodo.objects.filter(turma=fc.t_a1).update(estado="meio")
    with pytest.raises(ValidationError):
        ResultadoFinal(
            matricula=fc.m_joao, turma=fc.t_a1_outra, situacao="aprovado", fechado_por=fc.gestor
        ).save()
    with pytest.raises(ValidationError):
        FechamentoPeriodo(turma=fc.t_a1, periodo=fc.p_outro_ano, atualizado_por=fc.gestor).save()


def test_resultado_final_leitura_so_no_escopo_e_vazio_enquanto_aberto(fc):
    assert resultado_final(fc.gestor, fc.m_joao.pk) is None
    with pytest.raises(Http404):
        resultado_final(fc.gestor, 999999)


def test_guarda_a_versao_do_modelo_usada_por_disciplina(fc):
    m = criar_modelo(
        fc.u.admin_a, fc.ano.pk, nome="Par", modalidade="parecer", disciplina_id=fc.mat.pk
    )
    m = publicar_modelo(fc.u.admin_a, m.pk)
    notas_basicas(fc)
    fechar_tudo(fc)
    fechar_ano(fc.gestor, fc.t_a1.pk)
    d = ResultadoFinal.objects.get(matricula=fc.m_joao).disciplinas["Matemática"]
    assert (d["modelo_id"], d["modelo_versao"]) == (m.pk, 1)


# --- Concorrência (PostgreSQL) ------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(connection.vendor != "postgresql", reason="concorrência real só no PostgreSQL")
def test_fechar_periodo_e_lancar_ao_mesmo_tempo_nao_deixa_nota_em_periodo_fechado(fc):
    notas_basicas(fc)
    resultados = []

    def lanca():
        try:
            lancar_nota(fc.u.prof_a1, fc.g_mat.pk, fc.m_joao.pk, fc.p1.pk, 1)
            resultados.append("lancou")
        except ValidationError:
            resultados.append("recusou")
        finally:
            connection.close()

    def fecha():
        try:
            fechar_periodo(fc.gestor, fc.t_a1.pk, fc.p1.pk)
            resultados.append("fechou")
        finally:
            connection.close()

    ts = [threading.Thread(target=f) for f in (lanca, fecha, lanca, lanca)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    from apps.avaliacao.models import Nota

    # Depois de fechado, nenhum lançamento novo passa (a trava por turma serializa os dois lados).
    with pytest.raises(ValidationError):
        lancar_nota(fc.u.prof_a1, fc.g_mat.pk, fc.m_joao.pk, fc.p1.pk, 2)
    valor_final = Nota.objects.get(
        matricula=fc.m_joao, turma_disciplina=fc.g_mat, periodo=fc.p1
    ).valor
    assert valor_final in (8, 1)
    assert "fechou" in resultados
    assert (
        Nota.objects.get(matricula=fc.m_joao, turma_disciplina=fc.g_mat, periodo=fc.p1).valor
        == valor_final
    )


@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(connection.vendor != "postgresql", reason="concorrência real só no PostgreSQL")
def test_dois_fechamentos_de_ano_simultaneos_geram_um_so_conjunto(fc):
    notas_basicas(fc)
    fechar_tudo(fc)
    saidas = []

    def tarefa():
        try:
            fechar_ano(fc.gestor, fc.t_a1.pk)
            saidas.append("ok")
        except ValidationError:
            saidas.append("recusado")
        finally:
            connection.close()

    ts = [threading.Thread(target=tarefa) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert saidas.count("ok") == 1 and saidas.count("recusado") == 3
    assert ResultadoFinal.objects.count() == 2

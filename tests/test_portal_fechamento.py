"""Tela de fechamento de períodos da turma: só gestão, CSRF, justificativa e auditoria."""

from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.auditoria.models import RegistroAuditoria
from apps.avaliacao.fechamento import fechar_ano
from apps.avaliacao.models import EstadoFechamento, FechamentoPeriodo, ResultadoFinal
from apps.avaliacao.services import lancar_nota
from tests.helpers import logar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def pf(_av):  # noqa: F811
    return SimpleNamespace(**vars(_av))


def url(pf, pk=None):
    return reverse("portal:fechamento", args=[pk or pf.t_a1.pk])


def post(client, pf, **dados):
    return client.post(url(pf), dados)


def fechado(pf, periodo=None):
    return FechamentoPeriodo.objects.filter(
        turma=pf.t_a1, periodo=periodo or pf.p1, estado=EstadoFechamento.FECHADO
    ).exists()


def test_acesso_por_perfil(client, pf):
    assert client.get(url(pf)).status_code == 302
    for quem in (pf.sec_a1, pf.u.prof_a1):
        logar(client, quem)
        assert client.get(url(pf)).status_code == 403
        assert post(client, pf, acao="fechar", periodo=pf.p1.pk).status_code == 403
    assert not fechado(pf)
    for quem in (pf.u.gestor_b1, pf.gestor_a2):
        logar(client, quem)
        assert client.get(url(pf)).status_code == 404
    for quem in (pf.u.gestor_a1, pf.u.admin_a, pf.u.superuser):
        logar(client, quem)
        assert client.get(url(pf)).status_code == 200
    assert client.get(url(pf, 999999)).status_code == 404


def test_fechar_exige_confirmar_pendencias(client, pf):
    logar(client, pf.u.gestor_a1)
    r = post(client, pf, acao="fechar", periodo=pf.p1.pk)
    assert r.status_code == 200 and 'role="alert"' in r.content.decode()
    assert not fechado(pf)
    r = post(client, pf, acao="fechar", periodo=pf.p1.pk, permitir_pendencias="on")
    assert r.status_code == 302 and "salvo=1" in r["Location"] and fechado(pf)
    assert "Fechado" in client.get(r["Location"]).content.decode()


def test_fecha_sem_pendencias_e_audita(client, pf):
    for m in (pf.m_joao, pf.m_maria):
        for g in (pf.g_mat, pf.g_por):
            lancar_nota(pf.u.gestor_a1, g.pk, m.pk, pf.p1.pk, 7)
    logar(client, pf.u.gestor_a1)
    assert post(client, pf, acao="fechar", periodo=pf.p1.pk).status_code == 302
    assert fechado(pf)
    assert RegistroAuditoria.objects.filter(acao="periodo.fechado").count() == 1


def test_reabrir_exige_justificativa(client, pf):
    logar(client, pf.u.gestor_a1)
    post(client, pf, acao="fechar", periodo=pf.p1.pk, permitir_pendencias="on")
    r = post(client, pf, acao="reabrir", periodo=pf.p1.pk, justificativa="curta")
    assert r.status_code == 200 and "justificativa" in r.content.decode().lower()
    assert fechado(pf)
    r = post(client, pf, acao="reabrir", periodo=pf.p1.pk, justificativa="Correção de nota lançada")
    assert r.status_code == 302 and not fechado(pf)
    assert RegistroAuditoria.objects.filter(acao="periodo.reaberto").count() == 1


def test_ids_invalidos_e_acao_invalida(client, pf):
    logar(client, pf.u.gestor_a1)
    for periodo in ("lixo", "", 999999):
        r = post(client, pf, acao="fechar", periodo=periodo, permitir_pendencias="on")
        assert r.status_code == 200 and 'role="alert"' in r.content.decode()
    r = post(client, pf, acao="x", periodo=pf.p1.pk)
    assert r.status_code == 200 and "Ação inválida" in r.content.decode()
    assert not FechamentoPeriodo.objects.exists()


def test_ano_fechado_trava_a_tela(client, pf):
    for m in (pf.m_joao, pf.m_maria):
        for g in (pf.g_mat, pf.g_por):
            for p in (pf.p1, pf.p2):
                lancar_nota(pf.u.gestor_a1, g.pk, m.pk, p.pk, 7)
    logar(client, pf.u.gestor_a1)
    for p in (pf.p1, pf.p2):
        post(client, pf, acao="fechar", periodo=p.pk)
    fechar_ano(pf.u.gestor_a1, pf.t_a1.pk)
    html = client.get(url(pf)).content.decode()
    assert "já está fechado" in html
    assert 'value="fechar"' not in html and 'value="reabrir"' not in html  # sem ações de período
    assert 'value="reabrir_ano"' in html
    r = post(client, pf, acao="reabrir", periodo=pf.p1.pk, justificativa="Justificativa válida")
    assert r.status_code == 200 and 'role="alert"' in r.content.decode()


def test_csrf_e_metodos(pf):
    c = Client(enforce_csrf_checks=True)
    logar(c, pf.u.gestor_a1)
    assert c.post(url(pf), {"acao": "fechar", "periodo": pf.p1.pk}).status_code == 403
    c2 = Client()
    logar(c2, pf.u.gestor_a1)
    assert c2.put(url(pf)).status_code == 405


def test_link_na_turma_so_para_gestao(client, pf):
    turma = reverse("portal:turma", args=[pf.t_a1.pk])
    logar(client, pf.u.gestor_a1)
    assert url(pf) in client.get(turma).content.decode()
    logar(client, pf.u.prof_a1)
    assert url(pf) not in client.get(turma).content.decode()


def _preparar_ano(pf):
    for m in (pf.m_joao, pf.m_maria):
        for g in (pf.g_mat, pf.g_por):
            for p in (pf.p1, pf.p2):
                lancar_nota(pf.u.gestor_a1, g.pk, m.pk, p.pk, 7)


def _fechar_periodos(client, pf):
    for p in (pf.p1, pf.p2):
        post(client, pf, acao="fechar", periodo=p.pk)


def test_fechar_ano_grava_resultados_e_mostra(client, pf):
    _preparar_ano(pf)
    logar(client, pf.u.gestor_a1)
    r = post(client, pf, acao="fechar_ano")
    assert r.status_code == 200 and "períodos" in r.content.decode()  # períodos abertos
    _fechar_periodos(client, pf)
    r = post(client, pf, acao="fechar_ano")
    assert r.status_code == 302 and "salvo=1" in r["Location"]
    assert ResultadoFinal.objects.filter(turma=pf.t_a1).count() == 2
    html = client.get(url(pf)).content.decode()
    assert "Resultados finais" in html and "Aprovado" in html
    assert RegistroAuditoria.objects.filter(acao="ano.fechado").count() == 1
    r = post(client, pf, acao="fechar_ano")  # já fechado
    assert r.status_code == 200 and 'role="alert"' in r.content.decode()


def test_ano_incompleto_nao_fecha(client, pf):
    logar(client, pf.u.gestor_a1)
    for p in (pf.p1, pf.p2):
        post(client, pf, acao="fechar", periodo=p.pk, permitir_pendencias="on")
    r = post(client, pf, acao="fechar_ano")
    assert r.status_code == 200 and "sem nota" in r.content.decode()
    assert not ResultadoFinal.objects.exists()


def test_evadidos_so_entre_canceladas(client, pf):
    from apps.matriculas.services import encerrar_matricula

    _preparar_ano(pf)
    encerrar_matricula(pf.u.gestor_a1, pf.m_maria.pk, "cancelada", "Mudou de cidade")
    logar(client, pf.u.gestor_a1)
    _fechar_periodos(client, pf)
    html = client.get(url(pf)).content.decode()
    assert pf.m_maria.estudante.nome_completo in html and 'name="evadido"' in html
    r = post(client, pf, acao="fechar_ano", evadido=pf.m_joao.pk)  # ativa: recusada
    assert r.status_code == 200 and "canceladas" in r.content.decode()
    r = post(client, pf, acao="fechar_ano", evadido="lixo")
    assert r.status_code == 200 and not ResultadoFinal.objects.exists()
    r = post(client, pf, acao="fechar_ano", evadido=pf.m_maria.pk)
    assert r.status_code == 302
    assert ResultadoFinal.objects.get(matricula=pf.m_maria).situacao == "evadido"


def test_reabrir_ano_exige_justificativa_e_apaga_resultados(client, pf):
    _preparar_ano(pf)
    logar(client, pf.u.gestor_a1)
    _fechar_periodos(client, pf)
    post(client, pf, acao="fechar_ano")
    r = post(client, pf, acao="reabrir_ano", justificativa="curta")
    assert r.status_code == 200 and ResultadoFinal.objects.exists()
    r = post(client, pf, acao="reabrir_ano", justificativa="Erro no lançamento de nota")
    assert r.status_code == 302 and not ResultadoFinal.objects.exists()
    assert RegistroAuditoria.objects.filter(acao="ano.reaberto").count() == 1
    r = post(client, pf, acao="reabrir_ano", justificativa="Erro no lançamento de nota")
    assert r.status_code == 200  # não está fechado


def test_ano_so_para_gestao(client, pf):
    _preparar_ano(pf)
    for quem in (pf.sec_a1, pf.u.prof_a1):
        logar(client, quem)
        assert post(client, pf, acao="fechar_ano").status_code == 403
    assert not ResultadoFinal.objects.exists()

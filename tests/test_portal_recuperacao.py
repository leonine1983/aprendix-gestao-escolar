"""Tela de recuperação e conselho: lançamento por quem pode, conselho só da gestão."""

from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.auditoria.models import RegistroAuditoria
from apps.avaliacao.fechamento import fechar_ano, fechar_periodo
from apps.avaliacao.models import DecisaoConselho, NotaRecuperacao
from apps.avaliacao.services import lancar_nota
from tests.helpers import logar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def pr(_av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    lancar_nota(x.u.prof_a1, x.g_mat.pk, x.m_joao.pk, x.p1.pk, 3)
    lancar_nota(x.u.prof_a1, x.g_mat.pk, x.m_joao.pk, x.p2.pk, 4)  # média 3,5: abaixo
    lancar_nota(x.u.prof_a1, x.g_mat.pk, x.m_maria.pk, x.p1.pk, 9)  # aprovada por nota
    return x


def url(pr, g=None):
    return reverse("portal:recuperacao", args=[(g or pr.g_mat).pk])


def post(client, pr, **dados):
    return client.post(url(pr), dados)


def test_acesso_por_perfil(client, pr):
    assert client.get(url(pr)).status_code == 302
    logar(client, pr.prof2)
    assert client.get(url(pr)).status_code == 403
    for quem in (pr.u.gestor_b1, pr.gestor_a2):
        logar(client, quem)
        assert client.get(url(pr)).status_code == 404
    for quem in (pr.u.prof_a1, pr.u.gestor_a1, pr.u.admin_a, pr.u.superuser):
        logar(client, quem)
        assert client.get(url(pr)).status_code == 200
    assert client.get(reverse("portal:recuperacao", args=[999999])).status_code == 404


def test_lanca_recuperacao_e_recalcula(client, pr):
    logar(client, pr.u.prof_a1)
    html = client.get(url(pr)).content.decode()
    assert "Abaixo da média" in html
    r = post(client, pr, acao="recuperacao", **{f"r_{pr.m_joao.pk}": "7,5"})
    assert r.status_code == 302 and "salvo=1" in r["Location"]
    assert NotaRecuperacao.objects.get(matricula=pr.m_joao).valor == Decimal("7.50")
    html = client.get(r["Location"]).content.decode()
    assert "Alteração salva." in html and "Aprovado na recuperação" in html
    assert RegistroAuditoria.objects.filter(acao="recuperacao.lancada").count() == 1


def test_vazio_ignora_e_invalido_nao_grava_nada(client, pr):
    logar(client, pr.u.prof_a1)
    assert post(client, pr, acao="recuperacao", **{f"r_{pr.m_joao.pk}": ""}).status_code == 302
    assert not NotaRecuperacao.objects.exists()
    r = post(
        client,
        pr,
        acao="recuperacao",
        **{f"r_{pr.m_joao.pk}": "8", f"r_{pr.m_maria.pk}": "11"},
    )
    html = r.content.decode()
    assert r.status_code == 200 and 'role="alert"' in html and 'value="8"' in html
    assert not NotaRecuperacao.objects.exists()  # tudo ou nada


def test_ids_de_fora_sao_ignorados_e_acao_invalida(client, pr):
    logar(client, pr.u.prof_a1)
    r = post(client, pr, acao="recuperacao", **{"r_999999": "5", "r_abc": "5"})
    assert r.status_code == 302 and not NotaRecuperacao.objects.exists()
    r = post(client, pr, acao="x")
    assert r.status_code == 200 and "Ação inválida" in r.content.decode()


def test_conselho_so_gestao_com_justificativa(client, pr):
    logar(client, pr.u.prof_a1)
    assert "Aprovar pelo conselho" not in client.get(url(pr)).content.decode()
    r = post(client, pr, acao="conselho", matricula=pr.m_joao.pk, justificativa="Justificativa ok.")
    assert r.status_code == 403 and not DecisaoConselho.objects.exists()
    logar(client, pr.u.gestor_a1)
    html = client.get(url(pr)).content.decode()
    assert f'id="c_{pr.m_joao.pk}"' in html and f'id="c_{pr.m_maria.pk}"' not in html
    r = post(client, pr, acao="conselho", matricula=pr.m_joao.pk, justificativa="curta")
    assert r.status_code == 200 and 'role="alert"' in r.content.decode()
    r = post(client, pr, acao="conselho", matricula=pr.m_joao.pk, justificativa="Evolução no ano")
    assert r.status_code == 302 and DecisaoConselho.objects.count() == 1
    assert "Aprovado pelo conselho" in client.get(r["Location"]).content.decode()
    assert RegistroAuditoria.objects.filter(acao="conselho.aprovacao").count() == 1
    r = post(client, pr, acao="conselho", matricula=pr.m_joao.pk, justificativa="Evolução no ano")
    assert r.status_code == 200 and "já decidiu" in r.content.decode()


def test_conselho_nao_cabe_em_quem_passou_nem_com_id_ruim(client, pr):
    logar(client, pr.u.gestor_a1)
    r = post(
        client, pr, acao="conselho", matricula=pr.m_maria.pk, justificativa="Justificativa ok."
    )
    assert r.status_code == 200 and "sem aprovação por nota" in r.content.decode()
    for ruim in ("lixo", "", 999999):
        r = post(client, pr, acao="conselho", matricula=ruim, justificativa="Justificativa ok.")
        assert r.status_code in (200, 404)
    assert not DecisaoConselho.objects.exists()


def test_ano_fechado_bloqueia_recuperacao_e_conselho(client, pr):
    g = pr.u.gestor_a1
    lancar_nota(g, pr.g_mat.pk, pr.m_maria.pk, pr.p2.pk, 9)
    for m in (pr.m_joao, pr.m_maria):
        for p in (pr.p1, pr.p2):
            lancar_nota(g, pr.g_por.pk, m.pk, p.pk, 6)
    for p in (pr.p1, pr.p2):
        fechar_periodo(g, pr.t_a1.pk, p.pk)
    fechar_ano(g, pr.t_a1.pk)
    logar(client, pr.u.gestor_a1)
    r = post(client, pr, acao="recuperacao", **{f"r_{pr.m_joao.pk}": "7"})
    assert r.status_code == 200 and 'role="alert"' in r.content.decode()
    assert not NotaRecuperacao.objects.exists()
    r = post(client, pr, acao="conselho", matricula=pr.m_joao.pk, justificativa="Justificativa ok.")
    assert r.status_code == 200 and not DecisaoConselho.objects.exists()


def test_csrf_metodos_e_link(pr):
    c = Client(enforce_csrf_checks=True)
    logar(c, pr.u.prof_a1)
    assert c.post(url(pr), {"acao": "recuperacao"}).status_code == 403
    c2 = Client()
    logar(c2, pr.u.prof_a1)
    assert c2.put(url(pr)).status_code == 405
    turma = reverse("portal:turma", args=[pr.t_a1.pk])
    assert url(pr) in c2.get(turma).content.decode()

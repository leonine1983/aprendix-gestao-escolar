"""Tela de períodos do ano letivo: só administrador da rede, CSRF e regras dos serviços."""

from datetime import date
from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.avaliacao.services import lancar_nota
from apps.estrutura_academica.models import PeriodoLetivo
from tests.helpers import logar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def pp(_av):  # noqa: F811
    return SimpleNamespace(**vars(_av))


def url(pp):
    return reverse("portal:periodos", args=[pp.ano.pk])


def test_acesso(client, pp):
    assert client.get(url(pp)).status_code == 302
    for quem in (pp.u.gestor_a1, pp.sec_a1, pp.u.prof_a1):
        logar(client, quem)
        assert client.get(url(pp)).status_code == 403, quem
        assert client.post(url(pp), {"acao": "modelo", "modelo": "semestral"}).status_code == 403
    assert PeriodoLetivo.objects.filter(ano_letivo=pp.ano).count() == 2  # nada mudou
    logar(client, pp.u.gestor_b1)
    assert client.get(url(pp)).status_code == 404
    logar(client, pp.u.admin_a)
    assert client.get(url(pp)).status_code == 200
    assert client.get(reverse("portal:periodos", args=[999999])).status_code == 404


def test_aplica_modelo_pronto_quando_nao_ha_notas(client, pp):
    logar(client, pp.u.admin_a)
    r = client.post(url(pp), {"acao": "modelo", "modelo": "bimestral"})
    assert r.status_code == 302 and "salvo=1" in r["Location"]
    assert PeriodoLetivo.objects.filter(ano_letivo=pp.ano).count() == 4
    assert "Alteração salva." in client.get(r["Location"]).content.decode()


def test_modelo_recusado_com_notas_e_modelo_invalido(client, pp):
    lancar_nota(pp.u.prof_a1, pp.g_mat.pk, pp.m_joao.pk, pp.p1.pk, 8)
    logar(client, pp.u.admin_a)
    r = client.post(url(pp), {"acao": "modelo", "modelo": "bimestral"})
    assert r.status_code == 200 and 'role="alert"' in r.content.decode()
    assert PeriodoLetivo.objects.filter(ano_letivo=pp.ano).count() == 2
    for corpo in ({"acao": "modelo", "modelo": "x"}, {"acao": "outra"}, {}):
        assert client.post(url(pp), corpo).status_code == 200


def test_ajusta_datas_operacionais_mesmo_com_notas(client, pp):
    lancar_nota(pp.u.prof_a1, pp.g_mat.pk, pp.m_joao.pk, pp.p1.pk, 8)
    logar(client, pp.u.admin_a)
    r = client.post(
        url(pp),
        {"acao": "ajustar", "periodo": pp.p1.pk, "prazo_lancamento": "2026-06-30"},
    )
    assert r.status_code == 302
    pp.p1.refresh_from_db()
    assert pp.p1.prazo_lancamento == date(2026, 6, 30)
    html = client.get(url(pp)).content.decode()
    assert 'value="2026-06-30"' in html


def test_data_invalida_nao_grava(client, pp):
    logar(client, pp.u.admin_a)
    antes = pp.p1.prazo_lancamento
    r = client.post(
        url(pp), {"acao": "ajustar", "periodo": pp.p1.pk, "prazo_lancamento": "31/02/2026"}
    )
    assert r.status_code == 200 and "Data inválida" in r.content.decode()
    pp.p1.refresh_from_db()
    assert pp.p1.prazo_lancamento == antes


def test_gestor_de_outra_rede_nao_ajusta_periodo_por_id(client, pp):
    logar(client, pp.u.gestor_b1)
    r = client.post(
        url(pp), {"acao": "ajustar", "periodo": pp.p1.pk, "prazo_lancamento": "2026-06-30"}
    )
    assert r.status_code == 404
    pp.p1.refresh_from_db()
    assert pp.p1.prazo_lancamento != date(2026, 6, 30)


def test_csrf_e_metodo(pp):
    c = Client(enforce_csrf_checks=True)
    logar(c, pp.u.admin_a)
    assert c.post(url(pp), {"acao": "modelo", "modelo": "bimestral"}).status_code == 403
    assert PeriodoLetivo.objects.filter(ano_letivo=pp.ano).count() == 2
    cl = Client()
    logar(cl, pp.u.admin_a)
    assert cl.put(url(pp)).status_code == 405


def test_pagina_de_configuracao_lista_os_anos(client, pp):
    logar(client, pp.u.admin_a)
    html = client.get(
        reverse("portal:configuracao_avaliacao", args=[pp.rede_a.pk])
    ).content.decode()
    assert url(pp) in html

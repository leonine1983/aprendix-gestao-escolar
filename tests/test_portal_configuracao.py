"""Tela de configuração da avaliação: só administrador da rede, CSRF e validações."""

from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.auditoria.models import RegistroAuditoria
from apps.avaliacao.configuracao import configuracao_da_rede
from tests.helpers import logar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def pg(_av):  # noqa: F811
    return SimpleNamespace(**vars(_av))


def url(pg, rede=None):
    return reverse("portal:configuracao_avaliacao", args=[(rede or pg.rede_a).pk])


def test_acesso(client, pg):
    assert client.get(url(pg)).status_code == 302
    for quem in (pg.u.gestor_a1, pg.sec_a1, pg.u.prof_a1):  # na rede, mas sem ser administrador
        logar(client, quem)
        assert client.get(url(pg)).status_code == 403, quem
        assert client.post(url(pg), {"parecer_visivel_ao_responsavel": "on"}).status_code == 403
    logar(client, pg.u.gestor_b1)  # de outra rede
    assert client.get(url(pg)).status_code == 404
    assert not configuracao_da_rede(pg.rede_a.pk).parecer_visivel_ao_responsavel
    logar(client, pg.u.admin_a)
    assert client.get(url(pg)).status_code == 200
    assert client.get(url(pg, pg.rede_b)).status_code == 404
    assert client.get(reverse("portal:configuracao_avaliacao", args=[999999])).status_code == 404
    logar(client, pg.u.superuser)
    assert client.get(url(pg)).status_code == 200


def test_admin_salva_e_recarrega(client, pg):
    logar(client, pg.u.admin_a)
    r = client.post(
        url(pg),
        {
            "coordenador_pode_lancar": "on",
            "parecer_visivel_ao_responsavel": "on",
            "dependencia_habilitada": "on",
            "dependencia_max_disciplinas": "2",
        },
    )
    assert r.status_code == 302 and "salvo=1" in r["Location"]
    c = configuracao_da_rede(pg.rede_a.pk)
    assert (c.coordenador_pode_lancar, c.escola_pode_personalizar) == (True, False)
    assert c.parecer_visivel_ao_responsavel and c.dependencia_max_disciplinas == 2
    html = client.get(r["Location"]).content.decode()
    assert "Configuração salva." in html and 'name="coordenador_pode_lancar" checked' in html
    assert RegistroAuditoria.objects.filter(acao="avaliacao.config_atualizada").count() == 1


def test_desmarcar_desliga(client, pg):
    logar(client, pg.u.admin_a)
    client.post(url(pg), {"coordenador_pode_lancar": "on"})
    client.post(url(pg), {})
    assert not configuracao_da_rede(pg.rede_a.pk).coordenador_pode_lancar


@pytest.mark.parametrize(
    "dados",
    [
        {"dependencia_habilitada": "on"},  # sem limite
        {"dependencia_habilitada": "on", "dependencia_max_disciplinas": "0"},
        {"dependencia_habilitada": "on", "dependencia_max_disciplinas": "21"},
        {"dependencia_habilitada": "on", "dependencia_max_disciplinas": "abc"},
        {"dependencia_habilitada": "on", "dependencia_max_disciplinas": "1.5"},
    ],
)
def test_limite_de_dependencia_invalido_nao_grava(client, pg, dados):
    logar(client, pg.u.admin_a)
    r = client.post(url(pg), {**dados, "coordenador_pode_lancar": "on"})
    assert r.status_code == 200 and 'role="alert"' in r.content.decode()
    assert not configuracao_da_rede(pg.rede_a.pk).coordenador_pode_lancar  # nada gravado


def test_erro_preserva_o_que_foi_marcado(client, pg):
    logar(client, pg.u.admin_a)
    r = client.post(
        url(pg), {"dependencia_habilitada": "on", "parecer_visivel_ao_responsavel": "on"}
    )
    assert 'name="parecer_visivel_ao_responsavel" checked' in r.content.decode()


def test_painel_mostra_o_link_so_para_admin_da_rede(client, pg):
    logar(client, pg.u.admin_a)
    assert url(pg) in client.get(reverse("portal:painel")).content.decode()
    logar(client, pg.u.gestor_a1)
    assert url(pg) not in client.get(reverse("portal:painel")).content.decode()


def test_csrf_e_metodo(pg):
    c = Client(enforce_csrf_checks=True)
    logar(c, pg.u.admin_a)
    assert c.post(url(pg), {"coordenador_pode_lancar": "on"}).status_code == 403
    assert not configuracao_da_rede(pg.rede_a.pk).coordenador_pode_lancar
    cl = Client()
    logar(cl, pg.u.admin_a)
    assert cl.put(url(pg)).status_code == 405

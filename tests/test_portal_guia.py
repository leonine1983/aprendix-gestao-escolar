"""Guia de configuração: só administradores de rede (ou superusuário), só leitura."""

from types import SimpleNamespace

import pytest
from django.urls import reverse

from apps.portal.guia import LICOES
from tests.helpers import logar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def gu(_av):  # noqa: F811
    return SimpleNamespace(**vars(_av))


def test_sao_sete_licoes_completas():
    assert len(LICOES) == 7
    for licao in LICOES:
        assert licao["titulo"] and licao["resumo"] and licao["paragrafos"] and licao["dica"]


def test_acesso_por_perfil(client, gu):
    urls = [reverse("portal:guia")] + [reverse("portal:licao", args=[n]) for n in (1, 7)]
    for u in urls:
        assert client.get(u).status_code == 302
    for quem in (gu.u.gestor_a1, gu.u.prof_a1, gu.sec_a1):
        logar(client, quem)
        assert all(client.get(u).status_code == 403 for u in urls)
    for quem in (gu.u.admin_a, gu.u.superuser):
        logar(client, quem)
        assert all(client.get(u).status_code == 200 for u in urls)


def test_indice_lista_as_sete_licoes(client, gu):
    logar(client, gu.u.admin_a)
    html = client.get(reverse("portal:guia")).content.decode()
    assert all(reverse("portal:licao", args=[n]) in html for n in range(1, 8))


@pytest.mark.parametrize("numero", [0, 8, 999])
def test_licao_inexistente_404(client, gu, numero):
    logar(client, gu.u.admin_a)
    assert client.get(f"/guia/{numero}/").status_code == 404


def test_licao_com_links_para_as_telas_da_rede(client, gu):
    logar(client, gu.u.admin_a)
    rede = gu.ano.rede_id
    html3 = client.get(reverse("portal:licao", args=[3])).content.decode()
    assert reverse("portal:escalas", args=[rede]) in html3
    assert reverse("portal:modelos", args=[gu.ano.pk]) not in html3
    html1 = client.get(reverse("portal:licao", args=[1])).content.decode()
    assert reverse("portal:configuracao_avaliacao", args=[rede]) in html1
    html = client.get(reverse("portal:licao", args=[4])).content.decode()
    assert reverse("portal:modelos", args=[gu.ano.pk]) in html
    assert "Lição 4 de 7" in html


def test_nao_expoe_anos_de_outra_rede(client, gu):
    logar(client, gu.u.admin_a)
    html = client.get(reverse("portal:licao", args=[4])).content.decode()
    outros = [a.pk for a in gu.ano.__class__.objects.exclude(rede=gu.ano.rede)]
    assert all(reverse("portal:modelos", args=[p]) not in html for p in outros)


def test_navegacao_anterior_e_proxima(client, gu):
    logar(client, gu.u.admin_a)
    primeira = client.get(reverse("portal:licao", args=[1])).content.decode()
    ultima = client.get(reverse("portal:licao", args=[7])).content.decode()
    assert "Próxima" in primeira and "Anterior" not in primeira
    assert "Anterior" in ultima and "Próxima" not in ultima


def test_painel_do_admin_tem_o_link(client, gu):
    logar(client, gu.u.admin_a)
    assert reverse("portal:guia") in client.get(reverse("portal:painel")).content.decode()

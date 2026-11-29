"""Simulador de cálculo: só administrador da rede, sem gravar nada, valida entradas."""

from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.auditoria.models import RegistroAuditoria
from apps.avaliacao.configuracao import criar_modelo, definir_regra
from apps.avaliacao.models import Nota, NotaRecuperacao
from tests.helpers import logar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def si(_av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    x.m = criar_modelo(
        x.u.admin_a,
        x.ano.pk,
        nome="Simulado",
        modalidade="nota_numerica",
        criterios=[{"nome": "Prova", "pontuacao_maxima": "10"}],
    )
    return x


def url(si, pk=None):
    return reverse("portal:simulador", args=[pk or si.m.pk])


def simular(client, si, **dados):
    return client.post(url(si), dados)


def test_acesso(client, si):
    assert client.get(url(si)).status_code == 302
    for quem in (si.u.gestor_a1, si.u.prof_a1):
        logar(client, quem)
        assert client.get(url(si)).status_code == 403
    logar(client, si.u.gestor_b1)
    assert client.get(url(si)).status_code == 404
    logar(client, si.u.admin_a)
    assert client.get(url(si)).status_code == 200
    assert client.get(url(si, 999999)).status_code == 404


def test_calcula_com_a_regra_padrao_e_mostra_passos(client, si):
    logar(client, si.u.admin_a)
    r = simular(client, si, n_1="8", n_2="6,5", faltas="", carga_horaria="")
    html = r.content.decode()
    assert r.status_code == 200 and "Aprovado" in html and "7,25" in html
    assert "Passo a passo" in html and 'value="6,5"' in html


def test_reprova_por_faltas(client, si):
    logar(client, si.u.admin_a)
    r = simular(client, si, n_1="9", n_2="9", faltas="30", carga_horaria="100")
    assert "Reprovado por faltas" in r.content.decode()


def test_usa_a_regra_do_modelo(client, si):
    definir_regra(si.u.admin_a, si.m.pk, media_minima="9")
    logar(client, si.u.admin_a)
    html = simular(client, si, n_1="8", n_2="8").content.decode()
    assert "Abaixo da média" in html
    html = simular(client, si, n_1="8", n_2="8", recuperacao="10").content.decode()
    assert "Aprovado na recuperação" in html


@pytest.mark.parametrize(
    "dados",
    [
        {"n_1": "11"},
        {"n_1": "-1"},
        {"n_1": "abc"},
        {"n_1": "NaN"},
        {"n_1": "Infinity"},
        {"faltas": "x"},
        {"carga_horaria": "1e999"},
        {"recuperacao": "11"},
    ],
)
def test_entradas_invalidas_dao_erro_sem_500(client, si, dados):
    logar(client, si.u.admin_a)
    r = simular(client, si, **dados)
    assert r.status_code == 200 and 'role="alert"' in r.content.decode()


def test_nao_grava_nada(client, si):
    logar(client, si.u.admin_a)
    antes = RegistroAuditoria.objects.count()
    simular(client, si, n_1="8", n_2="7", recuperacao="9", faltas="1", carga_horaria="100")
    assert RegistroAuditoria.objects.count() == antes
    assert not Nota.objects.exists() and not NotaRecuperacao.objects.exists()


def test_csrf_e_metodos(si):
    c = Client(enforce_csrf_checks=True)
    logar(c, si.u.admin_a)
    assert c.post(url(si), {"n_1": "8"}).status_code == 403
    assert Client().put(url(si)).status_code in (302, 405)
    c2 = Client()
    logar(c2, si.u.admin_a)
    assert c2.put(url(si)).status_code == 405


def test_link_na_lista_de_modelos(client, si):
    logar(client, si.u.admin_a)
    r = client.get(reverse("portal:modelos", args=[si.ano.pk]))
    assert url(si) in r.content.decode()

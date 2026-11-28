"""Tela de critérios e regra de um modelo: só administrador da rede, CSRF e rascunho."""

from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.avaliacao.configuracao import criar_modelo, publicar_modelo
from apps.avaliacao.models import RegraResultado
from tests.helpers import logar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db

CRITERIOS = [
    {"nome": "Prova", "pontuacao_maxima": "6"},
    {"nome": "Trabalho", "pontuacao_maxima": "4"},
]


@pytest.fixture
def pr(_av):  # noqa: F811
    x = SimpleNamespace(**vars(_av))
    x.m = criar_modelo(
        x.u.admin_a, x.ano.pk, nome="Padrão", modalidade="nota_numerica", criterios=CRITERIOS
    )
    return x


def url(pr, m=None):
    return reverse("portal:modelo", args=[(m or pr.m).pk])


def regra(client, pr, **extra):
    dados = {
        "acao": "regra",
        "formula": "simples",
        "pesos": "",
        "media_minima": "6,5",
        "recuperacao": "nenhuma",
        "percentual_faltas": "30",
        "conselho_permitido": "on",
    }
    dados.update(extra)
    dados = {k: v for k, v in dados.items() if v is not None}
    return client.post(url(pr), dados)


def test_acesso(client, pr):
    assert client.get(url(pr)).status_code == 302
    for quem in (pr.u.gestor_a1, pr.sec_a1, pr.u.prof_a1):
        logar(client, quem)
        assert client.get(url(pr)).status_code == 403, quem
        assert regra(client, pr).status_code == 403
    logar(client, pr.u.gestor_b1)
    assert client.get(url(pr)).status_code == 404
    logar(client, pr.u.admin_a)
    assert client.get(url(pr)).status_code == 200
    assert client.get(reverse("portal:modelo", args=[999999])).status_code == 404
    assert not RegraResultado.objects.filter(media_minima=Decimal("6.5")).exists()


def test_salva_regra_e_reabre_com_os_valores(client, pr):
    logar(client, pr.u.admin_a)
    r = regra(client, pr, permite_dependencia=None)
    assert r.status_code == 302 and "salvo=1" in r["Location"]
    g = RegraResultado.objects.get(modelo=pr.m)
    assert (g.media_minima, g.percentual_faltas, g.recuperacao) == (
        Decimal("6.50"),
        Decimal("30.00"),
        "nenhuma",
    )
    assert g.conselho_permitido is True and g.permite_dependencia is False
    html = client.get(r["Location"]).content.decode()
    assert 'value="6.50"' in html or 'value="6,50"' in html
    assert 'name="permite_dependencia" checked' not in html  # desmarcado continua desmarcado
    assert 'name="conselho_permitido" checked' in html


def test_regra_ponderada_com_pesos(client, pr):
    logar(client, pr.u.admin_a)
    assert regra(client, pr, formula="ponderada", pesos="1 2").status_code == 302
    assert RegraResultado.objects.get(modelo=pr.m).pesos == [1, 2]
    assert 'value="1 2"' in client.get(url(pr)).content.decode()


@pytest.mark.parametrize(
    "extra",
    [
        {"formula": "magica"},
        {"formula": "ponderada", "pesos": ""},
        {"formula": "ponderada", "pesos": "1 abc"},
        {"formula": "simples", "pesos": "1 2"},
        {"media_minima": "11"},
        {"media_minima": "abc"},
        {"percentual_faltas": "101"},
        {"recuperacao": "x"},
    ],
)
def test_regra_invalida_nao_grava(client, pr, extra):
    logar(client, pr.u.admin_a)
    r = regra(client, pr, **extra)
    assert r.status_code == 200 and 'role="alert"' in r.content.decode()
    assert not RegraResultado.objects.filter(modelo=pr.m, media_minima=Decimal("6.5")).exists()


def test_criterios_salvam_e_validam(client, pr):
    logar(client, pr.u.admin_a)
    r = client.post(url(pr), {"acao": "criterios", "criterios": "Prova - 5\nTrabalho - 5"})
    assert r.status_code == 302
    assert [c.nome for c in pr.m.criterios.all()] == ["Prova", "Trabalho"]
    for ruim in ("", "Prova 5", "A - 1\nA - 2", "Prova - abc"):
        r = client.post(url(pr), {"acao": "criterios", "criterios": ruim})
        assert r.status_code == 200 and 'role="alert"' in r.content.decode()
    assert pr.m.criterios.count() == 2


def test_modelo_publicado_nao_aceita_alteracao(client, pr):
    publicar_modelo(pr.u.admin_a, pr.m.pk)
    logar(client, pr.u.admin_a)
    html = client.get(url(pr)).content.decode()
    assert "não pode ser alterado" in html and "Salvar regra" not in html
    r = regra(client, pr)
    assert r.status_code == 200 and "nova versão" in r.content.decode()
    assert client.post(url(pr), {"acao": "criterios", "criterios": "X - 10"}).status_code == 200


def test_checkbox_de_conselho_desmarcado_e_lembrado(client, pr):
    logar(client, pr.u.admin_a)
    regra(client, pr, conselho_permitido=None, permite_dependencia="on")
    assert RegraResultado.objects.get(modelo=pr.m).conselho_permitido is False
    html = client.get(url(pr)).content.decode()
    assert 'name="conselho_permitido" checked' not in html


def test_modelo_de_parecer_nao_mostra_criterios(client, pr):
    m = criar_modelo(pr.u.admin_a, pr.ano.pk, nome="Parecer", modalidade="parecer")
    logar(client, pr.u.admin_a)
    assert "Critérios" not in client.get(url(pr, m)).content.decode()


def test_acao_invalida_csrf_e_metodo(pr):
    cl = Client()
    logar(cl, pr.u.admin_a)
    assert cl.post(url(pr), {"acao": "x"}).status_code == 200
    assert cl.put(url(pr)).status_code == 405
    c = Client(enforce_csrf_checks=True)
    logar(c, pr.u.admin_a)
    assert regra(c, pr).status_code == 403

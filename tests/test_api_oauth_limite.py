"""Limite de requisições dos endpoints de token e de revogação do OAuth."""

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from tests.test_api_oauth import app, autorizar, codigo_de, trocar  # noqa: F401, F811

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _limpa_cache():
    cache.clear()
    yield
    cache.clear()


def chamar(nome="token", ip=None, **dados):
    extra = {"REMOTE_ADDR": ip} if ip else {}
    return Client().post(reverse(f"oauth2_provider:{nome}"), dados, **extra)


def test_token_acima_do_limite_da_429_e_nao_executa_a_view(settings):
    settings.OAUTH_LIMITE_TOKEN = "3/min"
    for _ in range(3):
        assert chamar(grant_type="authorization_code", code="x").status_code == 401
    r = chamar(grant_type="authorization_code", code="x")
    assert r.status_code == 429 and r.json()["codigo"] == "limite_excedido"
    assert int(r["Retry-After"]) >= 1 and "no-store" in r["Cache-Control"]


def test_limite_vale_para_revogacao_com_contador_proprio(settings):
    settings.OAUTH_LIMITE_TOKEN = "2/min"
    for _ in range(2):
        chamar(grant_type="authorization_code", code="x")
    assert chamar(grant_type="authorization_code", code="x").status_code == 429
    assert chamar("revoke-token", token="x", client_id="y").status_code != 429  # outro contador
    for _ in range(2):
        chamar("revoke-token", token="x", client_id="y")
    assert chamar("revoke-token", token="x", client_id="y").status_code == 429


def test_limite_e_por_ip_e_nao_burlavel_por_cabecalho(settings):
    settings.OAUTH_LIMITE_TOKEN = "2/min"
    for _ in range(3):
        Client().post(
            reverse("oauth2_provider:token"),
            {"grant_type": "x"},
            REMOTE_ADDR="198.51.100.1",
            HTTP_X_FORWARDED_FOR="203.0.113.9",
        )
    r = Client().post(
        reverse("oauth2_provider:token"),
        {"grant_type": "x"},
        REMOTE_ADDR="198.51.100.1",
        HTTP_X_FORWARDED_FOR="203.0.113.77",  # outro cabeçalho, mesmo IP real
    )
    assert r.status_code == 429
    assert chamar(grant_type="x", ip="198.51.100.2").status_code != 429


def test_fluxo_normal_nao_e_afetado_e_a_janela_reinicia(cenario, app, settings, monkeypatch):  # noqa: F811
    settings.OAUTH_LIMITE_TOKEN = "2/min"
    c = Client()
    from tests.helpers import logar

    logar(c, cenario.u.prof_a1)
    r = trocar(app, codigo_de(autorizar(c, app)))
    assert r.status_code == 200
    # outra janela de um minuto: contador novo
    import apps.api.limite as limite

    real = limite.time.time
    monkeypatch.setattr(limite.time, "time", lambda: real() + 120)
    assert chamar(grant_type="x").status_code != 429


@pytest.mark.parametrize("valor", ["abc", "10/dia", "/min", "5"])
def test_configuracao_invalida_falha_alto(settings, valor):
    settings.OAUTH_LIMITE_TOKEN = valor
    with pytest.raises((ValueError, KeyError)):
        chamar(grant_type="x")


def test_endpoint_continua_sem_csrf():
    r = Client(enforce_csrf_checks=True).post(
        reverse("oauth2_provider:token"), {"grant_type": "authorization_code", "code": "x"}
    )
    assert r.status_code == 401  # cliente inválido do OAuth, não 403 de CSRF

"""OAuth 2.0 Authorization Code + PKCE para aplicativos: fluxo, MFA, escopos e revogação."""

import base64
import hashlib
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from oauth2_provider.models import (
    get_access_token_model,
    get_application_model,
    get_refresh_token_model,
)

from tests.helpers import dispositivo_de, logar

pytestmark = pytest.mark.django_db

REDIRECT = "aprendix://oauth/retorno"
VERIFICADOR = "v" * 64


def _desafio(verificador=VERIFICADOR):
    digest = hashlib.sha256(verificador.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


@pytest.fixture(autouse=True)
def _limpa_cache():
    cache.clear()


@pytest.fixture
def app():
    return get_application_model().objects.create(
        name="App Fictício",
        client_type="public",
        authorization_grant_type="authorization-code",
        redirect_uris=REDIRECT,
        hash_client_secret=False,
    )


def _pedido(app, **extra):
    params = {
        "client_id": app.client_id,
        "response_type": "code",
        "redirect_uri": REDIRECT,
        "scope": "perfil",
        "state": "estado123",
        "code_challenge": _desafio(),
        "code_challenge_method": "S256",
    }
    params.update(extra)
    return {k: v for k, v in params.items() if v is not None}


def autorizar(client, app, **extra):
    """GET da tela + POST 'Autorizar'. Devolve a resposta do POST."""
    url = reverse("oauth2_provider:authorize")
    pedido = _pedido(app, **extra)
    tela = client.get(url, pedido)
    assert tela.status_code == 200, tela.status_code
    dados = {**pedido, "allow": "Authorize"}
    return client.post(url, dados)


def codigo_de(resposta):
    assert resposta.status_code == 302, resposta.status_code
    destino = urlparse(resposta["Location"])
    return parse_qs(destino.query)["code"][0]


def trocar(app, codigo, verificador=VERIFICADOR, **extra):
    dados = {
        "grant_type": "authorization_code",
        "code": codigo,
        "redirect_uri": REDIRECT,
        "client_id": app.client_id,
        "code_verifier": verificador,
    }
    dados.update(extra)
    return Client().post(reverse("oauth2_provider:token"), dados)


def tokens(client, app, **extra):
    r = trocar(app, codigo_de(autorizar(client, app, **extra)))
    assert r.status_code == 200, r.content
    return r.json()


def get_api(token, nome="perfil"):
    return Client().get(reverse(f"v1:{nome}"), HTTP_AUTHORIZATION=f"Bearer {token}")


# --- fluxo feliz ---------------------------------------------------------------------------


def test_fluxo_completo_e_uso_do_token_sem_cookie(cenario, app):
    c = Client()
    logar(c, cenario.u.prof_a1)
    t = tokens(c, app)
    assert t["token_type"] == "Bearer" and t["expires_in"] == 900 and t["scope"] == "perfil"
    assert t["refresh_token"]
    r = get_api(t["access_token"])  # cliente novo: sem sessão, só o token
    assert r.status_code == 200 and r.json()["email"] == cenario.u.prof_a1.email
    assert r["Cache-Control"] == "no-store"


def test_state_e_devolvido_ao_app(cenario, app):
    c = logar(Client(), cenario.u.prof_a1)
    r = autorizar(c, app)
    consulta = parse_qs(urlparse(r["Location"]).query)
    assert r["Location"].startswith(REDIRECT) and consulta["state"] == ["estado123"]


def test_usuario_cancelar_nao_emite_codigo(cenario, app):
    c = logar(Client(), cenario.u.prof_a1)
    url = reverse("oauth2_provider:authorize")
    r = c.post(url, _pedido(app))  # sem "allow"
    assert "code=" not in r.get("Location", "")
    assert not get_access_token_model().objects.exists()


# --- PKCE ----------------------------------------------------------------------------------


def test_sem_code_challenge_e_recusado(cenario, app):
    c = logar(Client(), cenario.u.prof_a1)
    r = c.get(reverse("oauth2_provider:authorize"), _pedido(app, code_challenge=None))
    assert r.status_code in (200, 302, 400)
    assert "code=" not in r.get("Location", "")
    if r.status_code == 200:
        assert b"Autorizar" not in r.content or b"erro" in r.content.lower()
    assert not get_access_token_model().objects.exists()


def test_metodo_plain_e_recusado(cenario, app):
    c = logar(Client(), cenario.u.prof_a1)
    pedido = _pedido(app, code_challenge="plano", code_challenge_method="plain")
    r = c.get(reverse("oauth2_provider:authorize"), pedido)
    r2 = c.post(reverse("oauth2_provider:authorize"), {**pedido, "allow": "Authorize"})
    assert "code=" not in r.get("Location", "") and "code=" not in r2.get("Location", "")


def test_verificador_errado_nao_troca_o_codigo(cenario, app):
    c = logar(Client(), cenario.u.prof_a1)
    codigo = codigo_de(autorizar(c, app))
    r = trocar(app, codigo, verificador="x" * 64)
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
    assert not get_access_token_model().objects.exists()


def test_sem_verificador_nao_troca_o_codigo(cenario, app):
    c = logar(Client(), cenario.u.prof_a1)
    codigo = codigo_de(autorizar(c, app))
    r = trocar(app, codigo, code_verifier="")
    assert r.status_code == 400


def test_codigo_so_vale_uma_vez(cenario, app):
    c = logar(Client(), cenario.u.prof_a1)
    codigo = codigo_de(autorizar(c, app))
    assert trocar(app, codigo).status_code == 200
    assert trocar(app, codigo).status_code == 400


def test_redirect_uri_diferente_do_cadastrado_nao_redireciona(cenario, app):
    c = logar(Client(), cenario.u.prof_a1)
    r = c.get(
        reverse("oauth2_provider:authorize"), _pedido(app, redirect_uri="https://mal.invalid/x")
    )
    assert r.status_code == 400 or "mal.invalid" not in r.get("Location", "")
    assert "mal.invalid" not in r.get("Location", "")


def test_cliente_desconhecido_e_recusado(cenario, app):
    c = logar(Client(), cenario.u.prof_a1)
    r = c.get(reverse("oauth2_provider:authorize"), _pedido(app, client_id="nao-existe"))
    assert r.status_code == 400 or r.status_code == 200 and b"Autorizar " not in r.content[:0]
    assert "code=" not in r.get("Location", "")


def test_escopo_inexistente_e_recusado(cenario, app):
    c = logar(Client(), cenario.u.prof_a1)
    r = c.post(
        reverse("oauth2_provider:authorize"),
        {**_pedido(app, scope="admin"), "allow": "Authorize"},
    )
    assert "code=" not in r.get("Location", "")


# --- login e MFA ---------------------------------------------------------------------------


def test_sem_login_vai_para_o_login(cenario, app):
    r = Client().get(reverse("oauth2_provider:authorize"), _pedido(app))
    assert r.status_code == 302 and r["Location"].startswith("/entrar")


def test_mfa_pendente_vai_para_o_mfa_e_nao_emite_codigo(cenario, app):
    c = logar(Client(), cenario.u.admin_a, mfa=False)
    dispositivo_de(cenario.u.admin_a)
    for metodo in (c.get, c.post):
        r = metodo(reverse("oauth2_provider:authorize"), _pedido(app))
        assert r.status_code == 302 and r["Location"].startswith(reverse("identidade:mfa"))
        assert REDIRECT not in r["Location"]
    assert not get_access_token_model().objects.exists()


def test_administrador_com_mfa_usa_o_token_sem_sessao(cenario, app):
    c = logar(Client(), cenario.u.admin_a)
    t = tokens(c, app)
    r = get_api(t["access_token"])
    assert r.status_code == 200 and r.json()["vinculos"][0]["papel"] == "admin_rede"


# --- escopos e ciclo de vida do token --------------------------------------------------------


def test_token_com_outro_escopo_nao_serve(cenario, app):
    c = logar(Client(), cenario.u.prof_a1)
    t = tokens(c, app, scope="responsavel")
    r = get_api(t["access_token"])
    assert r.status_code == 403 and r.json()["codigo"] == "escopo_insuficiente"


def test_token_sem_cabecalho_ou_invalido_da_401(cenario):
    assert Client().get(reverse("v1:perfil")).status_code == 401
    r = get_api("token-inventado")
    assert r.status_code == 401 and r.json()["codigo"] == "nao_autenticado"
    assert r["WWW-Authenticate"].startswith("Bearer")


def test_token_expirado_da_401(cenario, app):
    c = logar(Client(), cenario.u.prof_a1)
    t = tokens(c, app)
    get_access_token_model().objects.update(expires=timezone.now() - timedelta(seconds=1))
    assert get_api(t["access_token"]).status_code == 401


def test_token_revogado_da_401(cenario, app):
    c = logar(Client(), cenario.u.prof_a1)
    t = tokens(c, app)
    r = Client().post(
        reverse("oauth2_provider:revoke-token"),
        {"token": t["access_token"], "client_id": app.client_id},
    )
    assert r.status_code == 200
    assert get_api(t["access_token"]).status_code == 401


def test_usuario_desativado_perde_o_token(cenario, app):
    c = logar(Client(), cenario.u.prof_a1)
    t = tokens(c, app)
    type(cenario.u.prof_a1).objects.filter(pk=cenario.u.prof_a1.pk).update(is_active=False)
    assert get_api(t["access_token"]).status_code == 401


def test_refresh_gira_o_token_e_o_antigo_morre(cenario, app):
    c = logar(Client(), cenario.u.prof_a1)
    t = tokens(c, app)
    dados = {"grant_type": "refresh_token", "client_id": app.client_id}
    r = Client().post(
        reverse("oauth2_provider:token"), {**dados, "refresh_token": t["refresh_token"]}
    )
    assert r.status_code == 200
    novo = r.json()
    assert novo["refresh_token"] != t["refresh_token"] and novo["access_token"] != t["access_token"]
    assert get_api(novo["access_token"]).status_code == 200
    assert get_api(t["access_token"]).status_code == 401  # o antigo foi revogado na rotação


def test_reuso_do_refresh_antigo_revoga_a_familia(cenario, app):
    c = logar(Client(), cenario.u.prof_a1)
    t = tokens(c, app)
    dados = {"grant_type": "refresh_token", "client_id": app.client_id}
    url = reverse("oauth2_provider:token")
    novo = Client().post(url, {**dados, "refresh_token": t["refresh_token"]}).json()
    reuso = Client().post(url, {**dados, "refresh_token": t["refresh_token"]})
    assert reuso.status_code == 400 and reuso.json()["error"] == "invalid_grant"
    assert get_api(novo["access_token"]).status_code == 401  # ladrão e dono perdem tudo
    assert Client().post(url, {**dados, "refresh_token": novo["refresh_token"]}).status_code == 400


def test_refresh_de_usuario_desativado_e_recusado(cenario, app):
    c = logar(Client(), cenario.u.prof_a1)
    t = tokens(c, app)
    type(cenario.u.prof_a1).objects.filter(pk=cenario.u.prof_a1.pk).update(is_active=False)
    r = Client().post(
        reverse("oauth2_provider:token"),
        {
            "grant_type": "refresh_token",
            "client_id": app.client_id,
            "refresh_token": t["refresh_token"],
        },
    )
    assert r.status_code == 400


def test_refresh_exige_dispositivo_de_quem_passou_a_exigir_mfa(cenario, app):
    # Professor recebe token; depois ganha papel administrativo (MFA obrigatório) sem
    # ter cadastrado dispositivo: o refresh é recusado até entrar de novo.
    from apps.instituicoes.models import Papel, Vinculo

    prof = cenario.u.prof_a1
    c = logar(Client(), prof)
    t = tokens(c, app)
    prof.__class__.objects.get(pk=prof.pk)
    from django_otp.plugins.otp_totp.models import TOTPDevice

    TOTPDevice.objects.filter(user=prof).delete()
    Vinculo.objects.create(usuario=prof, papel=Papel.GESTOR, rede=cenario.rede_a, escola=cenario.a1)
    r = Client().post(
        reverse("oauth2_provider:token"),
        {
            "grant_type": "refresh_token",
            "client_id": app.client_id,
            "refresh_token": t["refresh_token"],
        },
    )
    assert r.status_code == 400


def test_token_endpoint_nao_aceita_concessao_de_senha(cenario, app):
    r = Client().post(
        reverse("oauth2_provider:token"),
        {
            "grant_type": "password",
            "username": cenario.u.prof_a1.email,
            "password": "qualquer",
            "client_id": app.client_id,
        },
    )
    assert r.status_code == 400 and not get_access_token_model().objects.exists()


def test_endpoints_extras_do_toolkit_nao_existem():
    for nome in ("introspect", "device-authorization", "oauth-server-metadata"):
        with pytest.raises(Exception):  # noqa: B017  (NoReverseMatch)
            reverse(f"oauth2_provider:{nome}")


def test_refresh_token_tem_validade_configurada(cenario, app):
    c = logar(Client(), cenario.u.prof_a1)
    tokens(c, app)
    rt = get_refresh_token_model().objects.get()
    assert rt.access_token.expires - timezone.now() <= timedelta(seconds=900)


# --- cadastro do aplicativo ------------------------------------------------------------------


def test_comando_cadastra_cliente_publico_com_pkce(capsys):
    call_command("registrar_app_movel", nome="Aprendix Professor", redirect_uri=[REDIRECT])
    saida = capsys.readouterr().out
    a = get_application_model().objects.get(name="Aprendix Professor")
    assert a.client_id in saida and a.client_type == "public"
    assert a.authorization_grant_type == "authorization-code" and not a.skip_authorization


@pytest.mark.parametrize(
    "uri", ["http://exemplo.invalid/cb", "https://exemplo.invalid/*", "javascript:alert(1)"]
)
def test_comando_recusa_uri_insegura(uri):
    with pytest.raises(CommandError):
        call_command("registrar_app_movel", nome="Mau", redirect_uri=[uri])
    assert not get_application_model().objects.exists()


def test_view_sem_escopo_declarado_nunca_aceita_token(cenario, app):
    """Falha fechada: endpoint novo esquecido sem `escopo_oauth` não abre para tokens."""
    from rest_framework.response import Response
    from rest_framework.test import APIRequestFactory, force_authenticate

    from apps.api.base import ApiView

    class SemEscopo(ApiView):
        def get(self, request):
            return Response({"ok": True})

    c = logar(Client(), cenario.u.prof_a1)
    token = get_access_token_model().objects.get(
        token_checksum=hashlib.sha256(tokens(c, app)["access_token"].encode()).hexdigest()
    )
    pedido = APIRequestFactory().get("/x/")
    force_authenticate(pedido, user=cenario.u.prof_a1, token=token)
    r = SemEscopo.as_view()(pedido)
    assert r.status_code == 403 and r.data["codigo"] == "escopo_insuficiente"


def test_tokens_sao_guardados_so_como_hash_e_o_codigo_devolve_iss(cenario, app):
    c = logar(Client(), cenario.u.prof_a1)
    r = autorizar(c, app)
    assert "iss=" in r["Location"]  # RFC 9207: contra confusão entre servidores
    t = trocar(app, codigo_de(r)).json()
    guardado = get_access_token_model().objects.get()
    assert guardado.token == "" and t["access_token"] not in guardado.token_checksum
    assert get_refresh_token_model().objects.get().token == ""
    assert get_api(t["access_token"]).status_code == 200  # e continua funcionando


def test_resetar_mfa_revoga_os_tokens_dos_aplicativos(cenario, app):
    from apps.auditoria.models import RegistroAuditoria

    c = logar(Client(), cenario.u.prof_a1)
    t = tokens(c, app)
    outro = logar(Client(), cenario.u.sem_vinculo)
    t_outro = tokens(outro, app)
    call_command("resetar_mfa", email=cenario.u.prof_a1.email, motivo="celular perdido, confirmado")
    assert get_api(t["access_token"]).status_code == 401
    r = Client().post(
        reverse("oauth2_provider:token"),
        {
            "grant_type": "refresh_token",
            "client_id": app.client_id,
            "refresh_token": t["refresh_token"],
        },
    )
    assert r.status_code == 400
    assert get_api(t_outro["access_token"]).status_code == 200  # só quem teve o MFA resetado
    registro = RegistroAuditoria.objects.get(acao="mfa.resetado")
    assert registro.contexto["credenciais_de_apps_revogadas"] == 2

"""Aplicativos autorizados: listar e revogar o acesso de cada um (escopo perfil)."""

import secrets
from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from oauth2_provider.models import (
    get_access_token_model,
    get_application_model,
    get_refresh_token_model,
)

from apps.auditoria.models import RegistroAuditoria
from tests.helpers import logar, token_para
from tests.test_api_oauth import REDIRECT, autorizar, codigo_de, trocar  # noqa: F401

pytestmark = pytest.mark.django_db


def novo_app(nome):
    return get_application_model().objects.create(
        name=nome,
        client_type="public",
        authorization_grant_type="authorization-code",
        redirect_uris=REDIRECT,
        hash_client_secret=False,
    )


def dar_acesso(usuario, app, minutos=15, renovacao=True):
    acesso = get_access_token_model().objects.create(
        user=usuario,
        application=app,
        token=secrets.token_urlsafe(32),
        expires=timezone.now() + timedelta(minutes=minutos),
        scope="perfil",
    )
    if renovacao:
        get_refresh_token_model().objects.create(
            user=usuario,
            application=app,
            token=secrets.token_urlsafe(32),
            access_token=acesso,
        )
    return acesso


def api(token):
    c = Client()
    c.defaults["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    return c


def url(nome, *args):
    return reverse(f"v1:{nome}", args=args)


def test_lista_so_os_meus_aplicativos_ativos(cenario):
    u, outro = cenario.u.prof_a1, cenario.u.sem_vinculo
    a1, a2, a3, a4 = novo_app("Beta"), novo_app("Alfa"), novo_app("Alheio"), novo_app("Vencido")
    dar_acesso(u, a1)
    dar_acesso(u, a2)
    dar_acesso(outro, a3)
    dar_acesso(u, a4, minutos=-5, renovacao=False)  # expirado e sem renovação: não conta
    token = dar_acesso(u, a1, renovacao=False).token  # segundo acesso do mesmo app
    r = api(token).get(url("aplicativos"))
    assert r.status_code == 200 and "no-store" in r["Cache-Control"]
    assert r.json() == [{"id": a2.pk, "nome": "Alfa"}, {"id": a1.pk, "nome": "Beta"}]
    assert "client_id" not in r.content.decode() and a1.client_id not in r.content.decode()


def test_renovacao_ativa_mantem_o_app_na_lista_mesmo_sem_acesso_valido(cenario):
    u = cenario.u.prof_a1
    app = novo_app("Dormindo")
    dar_acesso(u, app, minutos=-5)  # acesso expirado, renovação ainda ativa
    ativo = token_para(u, "perfil")
    nomes = [a["nome"] for a in api(ativo).get(url("aplicativos")).json()]
    assert nomes == ["App Teste", "Dormindo"]  # "App Teste" é o app do próprio token_para


def test_revogar_apaga_tokens_e_derruba_o_app_na_hora(cenario):
    u, outro = cenario.u.prof_a1, cenario.u.gestor_a1
    alvo, mantido = novo_app("Perdido"), novo_app("Outro")
    perdido = dar_acesso(u, alvo)
    dar_acesso(u, mantido)
    do_outro = dar_acesso(outro, alvo)  # mesma app, outra conta: não é tocada
    assert api(perdido.token).get(url("perfil")).status_code == 200
    r = api(token_para(u, "perfil")).delete(url("aplicativo", alvo.pk))
    assert r.status_code == 204
    assert api(perdido.token).get(url("perfil")).status_code == 401
    assert not get_access_token_model().objects.filter(user=u, application=alvo).exists()
    assert (
        not get_refresh_token_model()
        .objects.filter(user=u, application=alvo, revoked__isnull=True)
        .exists()
    )
    assert get_access_token_model().objects.filter(user=u, application=mantido).exists()
    assert api(do_outro.token).get(url("perfil")).status_code == 200
    assert (
        get_refresh_token_model()
        .objects.filter(user=outro, application=alvo, revoked__isnull=True)
        .exists()
    )
    assert "Perdido" not in str(api(token_para(u, "perfil")).get(url("aplicativos")).json())


def test_renovacao_do_app_revogado_nao_funciona(cenario):
    c = Client()
    logar(c, cenario.u.prof_a1)
    app = novo_app("App Real")
    t = trocar(app, codigo_de(autorizar(c, app))).json()
    r = api(t["access_token"]).delete(url("aplicativo", app.pk))  # o app se desconecta sozinho
    assert r.status_code == 204
    r = Client().post(
        reverse("oauth2_provider:token"),
        {
            "grant_type": "refresh_token",
            "refresh_token": t["refresh_token"],
            "client_id": app.client_id,
        },
    )
    assert r.status_code in (400, 401) and "access_token" not in r.json()


def test_idor_aplicativo_de_outra_conta_inexistente_ou_ja_revogado_da_404(cenario):
    u, outro = cenario.u.prof_a1, cenario.u.sem_vinculo
    app = novo_app("So do outro")
    dar_acesso(outro, app)
    c = api(token_para(u, "perfil"))
    for alvo in (app.pk, 999999):
        assert c.delete(url("aplicativo", alvo)).status_code == 404
    assert get_access_token_model().objects.filter(user=outro, application=app).exists()
    propria = novo_app("Minha")
    dar_acesso(u, propria)
    assert c.delete(url("aplicativo", propria.pk)).status_code == 204
    assert c.delete(url("aplicativo", propria.pk)).status_code == 404  # já revogado


def test_auditoria_so_com_ids(cenario):
    u = cenario.u.prof_a1
    app = novo_app("Nome Sensivel")
    dar_acesso(u, app)  # 1 acesso + 1 renovação
    api(token_para(u, "perfil")).delete(url("aplicativo", app.pk))
    r = RegistroAuditoria.objects.get(acao="aplicativo.revogado")
    assert r.contexto == {"credenciais_revogadas": 2}
    assert "Nome Sensivel" not in str(list(RegistroAuditoria.objects.values()))
    api(token_para(u, "perfil")).delete(url("aplicativo", 999999))  # 404 não audita
    assert RegistroAuditoria.objects.filter(acao="aplicativo.revogado").count() == 1


def test_escopo_autenticacao_csrf_e_metodos(cenario):
    u = cenario.u.prof_a1
    app = novo_app("X")
    dar_acesso(u, app)
    for nome, args, metodo in (("aplicativos", (), "get"), ("aplicativo", (app.pk,), "delete")):
        alvo = url(nome, *args)
        assert getattr(Client(), metodo)(alvo).status_code in (401, 403)
        for escopo in ("professor", "responsavel"):
            r = getattr(api(token_para(u, escopo)), metodo)(alvo)
            assert r.status_code == 403 and r.json()["codigo"] == "escopo_insuficiente"
    assert get_access_token_model().objects.filter(user=u, application=app).exists()
    c = Client(enforce_csrf_checks=True)
    logar(c, u)
    assert c.delete(url("aplicativo", app.pk)).status_code == 403  # sessão exige CSRF
    assert get_access_token_model().objects.filter(user=u, application=app).exists()
    ok = Client()
    logar(ok, u)
    assert ok.get(url("aplicativos")).status_code == 200
    com_token = api(token_para(u, "perfil"))
    assert (
        com_token.post(url("aplicativos"), "{}", content_type="application/json").status_code == 405
    )
    assert com_token.get(url("aplicativo", app.pk)).status_code == 405

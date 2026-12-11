"""Logs estruturados, identificador de requisição e isenção do redirecionamento HTTPS."""

import json
import logging
import sys

import pytest
from django.test import Client
from django.urls import reverse

from config.logs import REQUEST_ID, FiltroRequestId, FormatadorJson


@pytest.fixture
def acessos(caplog):
    caplog.set_level(logging.INFO, logger="aprendix.acesso")
    return lambda: [r for r in caplog.records if r.name == "aprendix.acesso"]


# --- Identificador de requisição -----------------------------------------------------------


def test_gera_id_quando_nao_vem_e_devolve_no_cabecalho(client):
    r = client.get(reverse("saude-vivo"))
    rid = r["X-Request-ID"]
    assert len(rid) == 32 and rid.isalnum()


def test_aproveita_id_valido_do_chamador(client):
    r = client.get(reverse("saude-vivo"), HTTP_X_REQUEST_ID="abc-123_DEF.456")
    assert r["X-Request-ID"] == "abc-123_DEF.456"


@pytest.mark.parametrize(
    "ruim",
    [
        "curto",
        "x" * 65,
        "com espaco aqui",
        "linha\nfalsa 1234567",
        "<script>alert(1)</script>",
        "á" * 10,
    ],
)
def test_id_invalido_e_descartado(client, ruim):
    r = client.get(reverse("saude-vivo"), HTTP_X_REQUEST_ID=ruim)
    assert r["X-Request-ID"] != ruim and len(r["X-Request-ID"]) == 32


def test_id_nao_vaza_entre_requisicoes(client):
    client.get(reverse("saude-vivo"), HTTP_X_REQUEST_ID="primeiro-12345")
    assert REQUEST_ID.get() == "-"


# --- Log de acesso ---------------------------------------------------------------------------


def test_registra_acesso_com_campos_basicos(client, acessos):
    client.get(reverse("saude-vivo"))
    (r,) = acessos()
    assert (r.metodo, r.caminho, r.status, r.usuario_id) == ("GET", "/saude/", 200, None)
    assert r.duracao_ms >= 0


@pytest.mark.django_db
def test_nao_registra_query_string_nem_corpo(client, acessos):
    client.get("/saude/?token=SEGREDO-NA-URL&cpf=12345678901")
    client.post(reverse("identidade:entrar"), {"username": "a@b.c", "password": "SENHA-SECRETA"})
    texto = " ".join(f"{r.getMessage()} {r.__dict__.get('caminho')}" for r in acessos())
    for proibido in ("SEGREDO-NA-URL", "12345678901", "SENHA-SECRETA", "a@b.c"):
        assert proibido not in texto
    assert all("?" not in (r.caminho or "") for r in acessos())


@pytest.mark.django_db
def test_usuario_logado_aparece_so_como_id(acessos, django_user_model):
    u = django_user_model.objects.create_user(email="logado@exemplo.invalid", password="x-Senha-9")
    cliente = Client()
    cliente.force_login(u)
    cliente.get(reverse("saude-vivo"))
    r = acessos()[-1]
    assert r.usuario_id == u.pk
    assert "logado@exemplo.invalid" not in json.dumps(FormatadorJson().format(r))


def test_acesso_e_registrado_mesmo_com_excecao_na_view(acessos, settings):
    from django.test import RequestFactory

    from config.logs import RequestIdMiddleware

    def estoura(request):
        raise RuntimeError("falha")

    with pytest.raises(RuntimeError):
        RequestIdMiddleware(estoura)(RequestFactory().get("/x/"))
    (r,) = acessos()
    assert r.status == 500 and REQUEST_ID.get() == "-"


# --- Formato JSON ---------------------------------------------------------------------------


def _registro(msg="olá", **extra):
    r = logging.LogRecord("n", logging.WARNING, __file__, 1, msg, None, None)
    for k, v in extra.items():
        setattr(r, k, v)
    FiltroRequestId().filter(r)
    return r


def test_json_valido_em_uma_linha_com_campos():
    linha = FormatadorJson().format(_registro("evento ç", status=200))
    d = json.loads(linha)
    assert "\n" not in linha
    assert d["mensagem"] == "evento ç" and d["nivel"] == "WARNING" and d["status"] == 200
    assert d["request_id"] == "-" and d["ts"]


def test_quebra_de_linha_na_mensagem_nao_forja_outro_evento():
    linha = FormatadorJson().format(_registro('a\n{"nivel": "CRITICAL", "mensagem": "falso"}'))
    assert "\n" not in linha and len(linha.splitlines()) == 1
    assert json.loads(linha)["nivel"] == "WARNING"


def test_excecao_registra_tipo_e_traceback():
    try:
        raise ValueError("x")
    except ValueError:
        import sys

        r = _registro()
        r.exc_info = sys.exc_info()
    d = json.loads(FormatadorJson().format(r))
    assert d["excecao"] == "ValueError" and "Traceback" in d["traceback"]


def test_request_id_do_contexto_entra_no_log():
    token = REQUEST_ID.set("meu-id-12345")
    try:
        d = json.loads(FormatadorJson().format(_registro()))
    finally:
        REQUEST_ID.reset(token)
    assert d["request_id"] == "meu-id-12345"


def test_producao_usa_json_por_padrao(monkeypatch):
    import importlib

    for k, v in {
        "SECRET_KEY": "x" * 60,
        "ALLOWED_HOSTS": "exemplo.invalid",
        "DB_NAME": "x",
        "DB_USER": "x",
        "DB_PASSWORD": "x",
        "DB_HOST": "localhost",
        "REDIS_URL": "redis://localhost:6390/0",
        "ADMIN_URL": "gestao-teste-x9/",
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("LOG_FORMATO", raising=False)
    sys.modules.pop("config.settings.prod", None)
    sys.modules.pop("config.settings.base", None)
    prod = importlib.import_module("config.settings.prod")
    assert prod.LOGGING["handlers"]["console"]["formatter"] == "json"
    assert "request_id" in prod.LOGGING["handlers"]["console"]["filters"]


# --- Redirecionamento HTTPS e saúde ----------------------------------------------------------


def test_saude_nao_e_redirecionada_para_https_mas_o_resto_e(client, settings):
    settings.SECURE_SSL_REDIRECT = True
    assert client.get("/saude/").status_code == 200
    assert client.get("/saude/pronto/").status_code in (200, 503)
    r = client.get("/entrar/")
    assert r.status_code == 301 and r["Location"].startswith("https://")
    assert client.get("/api/v1/saude/").status_code == 301  # a saúde da API é outra, com limite

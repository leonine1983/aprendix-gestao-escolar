"""Cache compartilhado (Redis) e contador dos limites de requisição.

Os testes com Redis de verdade rodam quando `REDIS_URL` aponta para um servidor acessível
(CI e desenvolvimento com `redis-server`); sem ele são pulados, e os testes de falha usam um
cache simulado ou uma porta fechada.
"""

import importlib
import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.core.cache import caches
from django.core.exceptions import ImproperlyConfigured
from django.test import Client
from django.urls import reverse

from apps.api import contador

REDIS = os.environ.get("REDIS_URL", "")


def _redis_ativo():
    if not REDIS:
        return False
    try:
        import redis

        return bool(redis.Redis.from_url(REDIS, socket_connect_timeout=1).ping())
    except Exception:
        return False


precisa_redis = pytest.mark.skipif(not _redis_ativo(), reason="sem Redis em REDIS_URL")


def _prod(monkeypatch, **extra):
    base = {
        "SECRET_KEY": "x" * 60,
        "ALLOWED_HOSTS": "exemplo.invalid",
        "DB_NAME": "x",
        "DB_USER": "x",
        "DB_PASSWORD": "x",
        "DB_HOST": "localhost",
        "ADMIN_URL": "gestao-teste-x9/",
    }
    base.update(extra)
    for k, v in base.items():
        monkeypatch.setenv(k, v)
    if "REDIS_URL" not in extra:
        monkeypatch.delenv("REDIS_URL", raising=False)
    for nome in ("config.settings.prod", "config.settings.base"):
        sys.modules.pop(nome, None)
    return importlib.import_module("config.settings.prod")


@pytest.fixture(autouse=True)
def _limpa():
    caches["default"].clear()
    yield
    caches["default"].clear()


# --- Configuração ----------------------------------------------------------------------------


def test_producao_sem_redis_nao_inicia(monkeypatch):
    with pytest.raises(ImproperlyConfigured, match="REDIS_URL"):
        _prod(monkeypatch)


def test_producao_com_redis_usa_o_backend_redis(monkeypatch):
    prod = _prod(monkeypatch, REDIS_URL="rediss://:senha@redis.exemplo.invalid:6380/0")
    c = prod.CACHES["default"]
    assert c["BACKEND"].endswith("RedisCache") and c["LOCATION"].startswith("rediss://")
    assert c["OPTIONS"]["socket_connect_timeout"] <= 5 and c["OPTIONS"]["socket_timeout"] <= 5
    assert c["KEY_PREFIX"] == "aprendix"


def test_desenvolvimento_sem_redis_usa_memoria(settings):
    assert settings.CACHES["default"]["BACKEND"].endswith("LocMemCache")


# --- Contador ---------------------------------------------------------------------------------


def test_contador_soma_dentro_da_janela_e_isola_chaves():
    assert [contador.contar("k1", 60) for _ in range(3)] == [1, 2, 3]
    assert contador.contar("k2", 60) == 1


def test_contador_recomeca_quando_a_chave_expira_entre_add_e_incr(monkeypatch):
    real = contador.cache.incr
    estado = {"n": 0}

    def incr(chave, *a, **k):
        estado["n"] += 1
        if estado["n"] == 1:
            contador.cache.delete(chave)  # expirou de verdade entre add e incr
            raise ValueError("Key not found")
        return real(chave, *a, **k)

    monkeypatch.setattr(contador.cache, "incr", incr)
    assert contador.contar("k3", 60) == 1
    assert contador.contar("k3", 60) == 2


class CacheQuebrado:
    def add(self, *a, **k):
        raise ConnectionError("redis fora")

    incr = add


def test_cache_indisponivel_devolve_none_e_registra_erro(monkeypatch, caplog):
    monkeypatch.setattr(contador, "cache", CacheQuebrado())
    with caplog.at_level(logging.ERROR):
        assert contador.contar("k4", 60) is None
    assert any("Cache indisponível" in r.getMessage() for r in caplog.records)


# --- Falha aberta nos usos --------------------------------------------------------------------


@pytest.mark.django_db
def test_oauth_continua_atendendo_com_cache_fora(monkeypatch, settings, caplog):
    settings.OAUTH_LIMITE_TOKEN = "1/min"
    monkeypatch.setattr(contador, "cache", CacheQuebrado())
    with caplog.at_level(logging.ERROR):
        codigos = [
            Client()
            .post(reverse("oauth2_provider:token"), {"grant_type": "authorization_code"})
            .status_code
            for _ in range(3)
        ]
    assert 429 not in codigos and 500 not in codigos  # limite não aplicado, mas atende
    assert any("Cache indisponível" in r.getMessage() for r in caplog.records)


def test_api_anonima_continua_atendendo_com_cache_fora(monkeypatch, caplog):
    from django.core.cache import cache as cache_padrao

    def quebra(*a, **k):
        raise ConnectionError("redis fora")

    monkeypatch.setattr(cache_padrao.__class__, "get", quebra, raising=False)
    with caplog.at_level(logging.ERROR):
        r = Client().get(reverse("v1:saude"))
    assert r.status_code == 200
    assert any("Cache indisponível" in x.getMessage() for x in caplog.records)


def test_redis_inalcancavel_nao_trava_nem_derruba(settings, caplog):
    """Porta fechada de verdade: a resposta vem rápida (timeout curto) e a requisição passa."""
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": "redis://127.0.0.1:1/0",
            "OPTIONS": {"socket_connect_timeout": 1, "socket_timeout": 1},
        }
    }
    inicio = time.monotonic()
    with caplog.at_level(logging.ERROR):
        r = Client().get(reverse("v1:saude"))
        assert contador.contar("k5", 60) is None
    assert r.status_code == 200 and time.monotonic() - inicio < 10


# --- Redis de verdade -------------------------------------------------------------------------


@pytest.fixture
def redis_real(settings):
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS,
            "KEY_PREFIX": f"teste{os.getpid()}",
            "OPTIONS": {"socket_connect_timeout": 2, "socket_timeout": 2},
        }
    }
    caches["default"].clear()
    yield
    caches["default"].clear()


@precisa_redis
def test_redis_conta_de_verdade_e_expira(redis_real):
    assert [contador.contar("r1", 1) for _ in range(3)] == [1, 2, 3]
    time.sleep(2.2)
    assert contador.contar("r1", 1) == 1  # a janela expirou no servidor


@precisa_redis
def test_redis_e_atomico_sob_concorrencia(redis_real):
    """40 requisições simultâneas, limite 10: exatamente 10 passam (sem passar a mais)."""
    with ThreadPoolExecutor(40) as pool:
        totais = list(pool.map(lambda _: contador.contar("r2", 60), range(40)))
    assert sorted(totais) == list(range(1, 41))
    assert sum(1 for t in totais if t <= 10) == 10


@precisa_redis
def test_dois_clientes_de_cache_compartilham_o_contador(redis_real, settings):
    """Simula dois processos: instâncias de cliente independentes veem o mesmo contador."""
    from django.core.cache import CacheHandler

    a = CacheHandler(settings.CACHES)["default"]
    b = CacheHandler(settings.CACHES)["default"]
    a.add("r3", 0, 60)
    assert a.incr("r3") == 1
    assert b.incr("r3") == 2
    assert a.incr("r3") == 3


@precisa_redis
@pytest.mark.django_db
def test_limite_do_oauth_vale_entre_processos(redis_real, settings):
    settings.OAUTH_LIMITE_TOKEN = "2/min"

    def chamar():
        return (
            Client()
            .post(
                reverse("oauth2_provider:token"), {"grant_type": "authorization_code", "code": "x"}
            )
            .status_code
        )

    assert [chamar() for _ in range(3)] == [401, 401, 429]

"""Garante que a configuração segura não regride."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured

from config.env import env, env_bool, env_list

RAIZ = Path(__file__).resolve().parents[1]

AMBIENTE_PROD_VALIDO = {
    "DJANGO_SETTINGS_MODULE": "config.settings.prod",
    "SECRET_KEY": "valor-de-teste-gerado-no-processo",
    "ALLOWED_HOSTS": "exemplo.invalid",
    "DB_NAME": "x",
    "DB_USER": "x",
    "DB_PASSWORD": "x",
    "DB_HOST": "localhost",
    "REDIS_URL": "redis://localhost:6379/0",
    "ADMIN_URL": "gestao-teste-x9/",
}


def _rodar_prod(ambiente, codigo):
    base = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(RAIZ)}
    return subprocess.run(
        [sys.executable, "-c", codigo],
        env={**base, **ambiente},
        capture_output=True,
        text=True,
        cwd=RAIZ,
        check=False,
    )


def test_env_obrigatoria_ausente_falha(monkeypatch):
    monkeypatch.delenv("VARIAVEL_INEXISTENTE", raising=False)
    with pytest.raises(ImproperlyConfigured):
        env("VARIAVEL_INEXISTENTE", required=True)


def test_env_bool_e_lista(monkeypatch):
    monkeypatch.setenv("FLAG_X", "true")
    monkeypatch.setenv("LISTA_X", "a, b ,,c")
    assert env_bool("FLAG_X") is True
    assert env_list("LISTA_X") == ["a", "b", "c"]
    assert env_bool("FLAG_AUSENTE", default=False) is False


def test_producao_falha_sem_secret_key():
    ambiente = {k: v for k, v in AMBIENTE_PROD_VALIDO.items() if k != "SECRET_KEY"}
    resultado = _rodar_prod(ambiente, "import config.settings.prod")
    assert resultado.returncode != 0
    assert "SECRET_KEY" in resultado.stderr


def test_producao_falha_sem_allowed_hosts():
    ambiente = {k: v for k, v in AMBIENTE_PROD_VALIDO.items() if k != "ALLOWED_HOSTS"}
    resultado = _rodar_prod(ambiente, "import config.settings.prod")
    assert resultado.returncode != 0
    assert "ALLOWED_HOSTS" in resultado.stderr


def test_producao_falha_sem_redis_url():
    ambiente = {k: v for k, v in AMBIENTE_PROD_VALIDO.items() if k != "REDIS_URL"}
    resultado = _rodar_prod(ambiente, "import config.settings.prod")
    assert resultado.returncode != 0
    assert "REDIS_URL" in resultado.stderr


@pytest.mark.parametrize("valor", ["admin/", "admin", "/admin/"])
def test_producao_recusa_admin_url_padrao(valor):
    resultado = _rodar_prod(
        {**AMBIENTE_PROD_VALIDO, "ADMIN_URL": valor}, "import config.settings.prod"
    )
    assert resultado.returncode != 0 and "ADMIN_URL" in resultado.stderr


def test_producao_exige_admin_url_explicita():
    ambiente = {k: v for k, v in AMBIENTE_PROD_VALIDO.items() if k != "ADMIN_URL"}
    resultado = _rodar_prod(ambiente, "import config.settings.prod")
    assert resultado.returncode != 0 and "ADMIN_URL" in resultado.stderr


def test_producao_configuracao_segura():
    codigo = (
        "import json, config.settings.prod as s;"
        "print(json.dumps({'debug': s.DEBUG, 'ssl': s.SECURE_SSL_REDIRECT,"
        "'sess': s.SESSION_COOKIE_SECURE, 'csrf': s.CSRF_COOKIE_SECURE,"
        "'hsts': s.SECURE_HSTS_SECONDS, 'hosts': s.ALLOWED_HOSTS}))"
    )
    resultado = _rodar_prod(AMBIENTE_PROD_VALIDO, codigo)
    assert resultado.returncode == 0, resultado.stderr
    dados = json.loads(resultado.stdout)
    assert dados["debug"] is False
    assert dados["ssl"] is True
    assert dados["sess"] is True
    assert dados["csrf"] is True
    assert dados["hsts"] >= 31536000
    assert dados["hosts"] == ["exemplo.invalid"]


def test_nenhum_segredo_no_codigo():
    """Regressão do achado da Fase 1: SECRET_KEY fixa e chave privada no repositório."""
    proibidos = ("django-insecure-", "BEGIN PRIVATE KEY", "BEGIN RSA PRIVATE KEY")
    for caminho in (RAIZ / "config").rglob("*.py"):
        texto = caminho.read_text(encoding="utf-8")
        for termo in proibidos:
            assert termo not in texto, f"{termo!r} encontrado em {caminho}"
    assert not list(RAIZ.glob("*.pem"))

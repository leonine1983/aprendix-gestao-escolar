"""Leitura de variáveis de ambiente.

Regra do projeto: segredos nunca têm valor padrão no código. Se uma variável
obrigatória estiver ausente, a aplicação falha ao iniciar.
"""

import ipaddress
import os

from django.core.exceptions import ImproperlyConfigured

_VERDADEIRO = {"1", "true", "yes", "on", "sim"}


def env(nome, default=None, *, required=False):
    valor = os.environ.get(nome)
    if valor is None or valor.strip() == "":
        if required:
            raise ImproperlyConfigured(f"Variável de ambiente obrigatória ausente: {nome}")
        return default
    return valor.strip()


def env_bool(nome, default=False):
    valor = env(nome)
    if valor is None:
        return default
    return valor.lower() in _VERDADEIRO


def env_int(nome, default):
    valor = env(nome)
    if valor is None:
        return default
    try:
        return int(valor)
    except ValueError as exc:
        raise ImproperlyConfigured(f"{nome} deve ser um número inteiro") from exc


def env_list(nome, default=None, *, required=False):
    valor = env(nome, required=required)
    if valor is None:
        return list(default or [])
    return [item.strip() for item in valor.split(",") if item.strip()]


def postgres_from_env():
    """Configuração PostgreSQL. Todas as credenciais vêm do ambiente."""
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("DB_NAME", required=True),
        "USER": env("DB_USER", required=True),
        "PASSWORD": env("DB_PASSWORD", required=True),
        "HOST": env("DB_HOST", required=True),
        "PORT": env("DB_PORT", "5432"),
        "CONN_MAX_AGE": env_int("DB_CONN_MAX_AGE", 60),
        "CONN_HEALTH_CHECKS": True,
    }


def redes_confiaveis(valores):
    """Valida e converte CIDRs de proxies confiáveis. Entrada inválida falha ao iniciar."""
    redes = []
    for bruto in valores:
        try:
            redes.append(ipaddress.ip_network(bruto, strict=False))
        except ValueError:
            raise ImproperlyConfigured(f"PROXIES_CONFIAVEIS: rede inválida {bruto!r}.") from None
    return tuple(redes)

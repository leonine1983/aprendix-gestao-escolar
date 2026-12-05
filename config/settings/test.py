"""Testes. Usa PostgreSQL quando DB_HOST estiver definido (CI); senão, SQLite em memória.

Testes de concorrência e de índices parciais só valem em PostgreSQL.
"""

from django.core.management.utils import get_random_secret_key

from config.env import env, postgres_from_env

from .base import *  # noqa: F403

DEBUG = False
SECRET_KEY = get_random_secret_key()
ALLOWED_HOSTS = ["testserver", "localhost"]

if env("DB_HOST"):
    DATABASES = {"default": postgres_from_env()}
else:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
OAUTH_LIMITE_TOKEN = "1000/min"  # noqa: S105  # a suíte faz muitas trocas; o limite tem teste próprio

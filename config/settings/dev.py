"""Desenvolvimento local. Nunca usar em produção."""

from django.core.management.utils import get_random_secret_key

from config.env import env, env_list, postgres_from_env

from .base import *  # noqa: F403

DEBUG = True

# Sem segredo no código: se SECRET_KEY não for informada, gera uma chave
# aleatória a cada início (as sessões não sobrevivem a reinícios).
SECRET_KEY = env("SECRET_KEY") or get_random_secret_key()

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

DATABASES = {"default": postgres_from_env()}

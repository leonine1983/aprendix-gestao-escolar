"""Desenvolvimento local. Nunca usar em produção."""

from pathlib import Path

from django.core.management.utils import get_random_secret_key

from config.env import carregar_dotenv, env, env_list, postgres_from_env

# `.env` na raiz do projeto, só em desenvolvimento (antes de ler qualquer variável).
carregar_dotenv(Path(__file__).resolve().parents[2] / ".env")

from .base import *  # noqa: F403,E402

DEBUG = True

# Sem segredo no código: se SECRET_KEY não for informada, gera uma chave
# aleatória a cada início (as sessões não sobrevivem a reinícios).
SECRET_KEY = env("SECRET_KEY") or get_random_secret_key()

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

DATABASES = {"default": postgres_from_env()}

# Sem servidor de e-mail em desenvolvimento, a mensagem (com o código) sai no terminal.
if not EMAIL_SERVIDOR:  # noqa: F405
    MAILERS = {"default": {"BACKEND": "django.core.mail.backends.console.EmailBackend"}}
    MFA_EMAIL_ATIVO = True

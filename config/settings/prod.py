"""Produção. Toda configuração sensível vem do ambiente; ausência = falha ao iniciar."""

from django.core.exceptions import ImproperlyConfigured

from config.env import env, env_bool, env_int, env_list, postgres_from_env

from .base import *  # noqa: F403

DEBUG = False

SECRET_KEY = env("SECRET_KEY", required=True)
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", required=True)
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", default=[])

# Logs em JSON por padrão em produção (uma linha por evento, com request_id).
LOGGING["handlers"]["console"]["formatter"] = env("LOG_FORMATO", "json")  # noqa: F405

# O administrador não pode ficar no endereço padrão (alvo de varredura automática).
if ADMIN_URL.strip("/") == "admin":  # noqa: F405
    raise ImproperlyConfigured("ADMIN_URL não pode ser o padrão 'admin/' em produção.")

# Limites de requisição precisam de contador COMPARTILHADO entre processos (Redis).
if not REDIS_URL:  # noqa: F405
    raise ImproperlyConfigured(
        "REDIS_URL é obrigatória em produção: sem cache compartilhado cada processo teria o "
        "seu próprio contador e os limites de requisição seriam burláveis."
    )

DATABASES = {"default": postgres_from_env()}

# HTTPS
SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = env_int("SECURE_HSTS_SECONDS", 31536000)
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", False)
SECURE_HSTS_PRELOAD = False

# Só habilitar atrás de um proxy confiável que sobrescreva este cabeçalho.
if env_bool("TRUST_PROXY_SSL_HEADER", False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

# E-mail: configurar na Fase 4 (identidade), usando a API MAILERS do Django 6.1,
# já que EMAIL_* está obsoleto. Nenhuma credencial de e-mail existe nesta fase.

# Escolhas deliberadas, dependentes do domínio de implantação (ver docs/SEGURANCA.md):
# W005 = HSTS em subdomínios (SECURE_HSTS_INCLUDE_SUBDOMAINS), W021 = lista de preload.
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]

# Em produção a IA só liga com provedor real; o simulado devolve texto de mentira.
if IA_HABILITADA and IA_PROVEDOR == "simulado":  # noqa: F405
    raise ImproperlyConfigured("IA_HABILITADA em produção exige um provedor real (ADR 009).")

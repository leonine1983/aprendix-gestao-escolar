"""Configuração comum a todos os ambientes.

Não define SECRET_KEY, DEBUG, ALLOWED_HOSTS nem banco de dados: cada ambiente
(dev, test, prod) os define explicitamente.
"""

from pathlib import Path

from django.utils.csp import CSP

from config.env import env, env_bool, env_int, env_list, redes_confiaveis

BASE_DIR = Path(__file__).resolve().parents[2]

INSTALLED_APPS = [
    "apps.identidade.admin_config.AdminComMfaConfig",  # admin do Django que exige MFA verificado
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_static",
    "django_otp.plugins.otp_email",
    "rest_framework",
    "drf_spectacular",
    "oauth2_provider",
    # Domínio, na ordem de dependência (cada módulo só importa os anteriores).
    "apps.auditoria",
    "apps.identidade",
    "apps.instituicoes",
    "apps.estrutura_academica",
    "apps.estudantes",
    "apps.responsaveis",
    "apps.matriculas",
    "apps.frequencia",
    "apps.avaliacao",
    "apps.indicadores",  # indicadores de gestão (só leitura, sem modelos)
    "apps.ia",  # Aprendix IA: rascunhos com revisão humana (ADR 009)
    "apps.comunicados",  # avisos por escola/turma com histórico e confirmação de leitura
    "apps.planejamento",  # planos de aula por disciplina, com versões e rascunho privado
    "apps.portal",
    "apps.integracoes",  # RH e Merenda por API; sem modelos
    "apps.api",  # interface para aplicativos; depende de todos os anteriores
]

AUTH_USER_MODEL = "identidade.Usuario"

# MFA (TOTP). Obrigatório para superusuário, is_staff e papéis administrativos.
OTP_TOTP_ISSUER = "Aprendix"
MFA_CODIGOS_DE_RECUPERACAO = 10

# Login
# Link de ativação/redefinição vale 72 h e só uma vez.
PASSWORD_RESET_TIMEOUT = env_int("PASSWORD_RESET_TIMEOUT", 72 * 3600)
LOGIN_URL = "identidade:entrar"

# E-mail (recuperação do MFA). Sem EMAIL_SERVIDOR a opção por e-mail não aparece.
EMAIL_SERVIDOR = env("EMAIL_SERVIDOR")
MFA_EMAIL_ATIVO = bool(EMAIL_SERVIDOR)
if EMAIL_SERVIDOR:
    MAILERS = {
        "default": {
            "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
            "OPTIONS": {
                "host": EMAIL_SERVIDOR,
                "port": env_int("EMAIL_PORTA", 587),
                "username": env("EMAIL_USUARIO") or "",
                "password": env("EMAIL_SENHA") or "",
                "use_tls": env_bool("EMAIL_TLS", True),
                "timeout": 10,
            },
        }
    }
DEFAULT_FROM_EMAIL = env("EMAIL_REMETENTE") or "nao-responda@localhost"
OTP_EMAIL_SENDER = DEFAULT_FROM_EMAIL
OTP_EMAIL_SUBJECT = "Aprendix: código para recuperar o acesso"
OTP_EMAIL_BODY_TEMPLATE = (
    "Seu código de recuperação é {{ token }}. Ele vale por 10 minutos e só pode ser "
    "usado uma vez. Se não foi você que pediu, troque sua senha e avise o suporte."
)
OTP_EMAIL_TOKEN_VALIDITY = 600
OTP_EMAIL_COOLDOWN_DURATION = 60
MFA_EMAIL_MAX_POR_HORA = 5
LOGIN_REDIRECT_URL = "/painel/"
LOGOUT_REDIRECT_URL = "identidade:entrar"

# Limite de tentativas de login. Janela deslizante; vale para e-mails inexistentes também.
LOGIN_JANELA_SEGUNDOS = env_int("LOGIN_JANELA_SEGUNDOS", 900)
LOGIN_MAX_FALHAS_EMAIL = env_int("LOGIN_MAX_FALHAS_EMAIL", 5)
LOGIN_MAX_FALHAS_IP = env_int("LOGIN_MAX_FALHAS_IP", 20)

MIDDLEWARE = [
    "config.logs.RequestIdMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = Path(env("MEDIA_ROOT", str(BASE_DIR / "media")))

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Sessão e cookies
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = env_int("SESSION_COOKIE_AGE", 3600)
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
CSRF_COOKIE_SAMESITE = "Lax"

# Content Security Policy: tudo só do próprio site; sem script/estilo inline.
SECURE_CSP = {
    "default-src": [CSP.NONE],
    "script-src": [CSP.SELF],
    "style-src": [CSP.SELF],
    "img-src": [CSP.SELF, "data:"],
    "font-src": [CSP.SELF],
    "connect-src": [CSP.SELF],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
    "base-uri": [CSP.NONE],
    "object-src": [CSP.NONE],
}

# Cabeçalhos de segurança
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"request_id": {"()": "config.logs.FiltroRequestId"}},
    "formatters": {
        "padrao": {"format": "%(asctime)s %(levelname)s %(request_id)s %(name)s %(message)s"},
        "json": {"()": "config.logs.FormatadorJson"},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": env("LOG_FORMATO", "padrao"),  # "json" em produção (ver prod.py)
            "filters": ["request_id"],
        },
    },
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
}

# O balanceador verifica a saúde por HTTP puro; essas rotas não devolvem dado algum.
SECURE_REDIRECT_EXEMPT = [r"^saude/"]

# Cache compartilhado (limites de requisição). Com REDIS_URL usa Redis (obrigatório em produção:
# vários processos); sem ela, memória do processo (só desenvolvimento e testes).
# Use `rediss://` (TLS) e senha no URL em produção; o URL nunca vai para log.
REDIS_URL = env("REDIS_URL", "")
if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
            "KEY_PREFIX": env("CACHE_PREFIXO", "aprendix"),
            "OPTIONS": {"socket_connect_timeout": 2, "socket_timeout": 2},
        }
    }
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

ADMIN_URL = env("ADMIN_URL", "admin/")

# API v1 (ADR 010). Autenticação e permissão padrão fecham o acesso; cada view relaxa por escolha.
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.api.autenticacao.TokenOAuth",
        "apps.api.autenticacao.SessaoApi",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["apps.api.permissions.AutenticadoComMfa"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_PAGINATION_CLASS": "apps.api.paginacao.Paginacao",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "apps.api.erros.tratar_excecao",
    "DEFAULT_THROTTLE_CLASSES": [
        "apps.api.throttles.AnonimoPorIp",
        "apps.api.throttles.UsuarioPorIp",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": env("API_LIMITE_ANONIMO", "30/min"),
        "user": env("API_LIMITE_USUARIO", "120/min"),
    },
    # O IP vem de `apps.auditoria.ip` (PROXIES_CONFIAVEIS); NUM_PROXIES do DRF não é usado.
    "NUM_PROXIES": 0,
}

# Redes dos proxies reversos em que se confia para ler X-Forwarded-For (CIDRs separados por
# vírgula). Vazio = nunca confia no cabeçalho (padrão seguro). Ver docs/PRODUCAO.md.
PROXIES_CONFIAVEIS = [str(r) for r in redes_confiaveis(env_list("PROXIES_CONFIAVEIS", default=[]))]

SPECTACULAR_SETTINGS = {
    "TITLE": "Aprendix — API v1",
    "DESCRIPTION": (
        "Interface para aplicativos de professores e responsáveis. Contrato em evolução (ADR 010)."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "SORT_OPERATIONS": True,
}

# OAuth 2.0 para aplicativos (ADR 010): PKCE obrigatório (só S256), token de acesso curto,
# refresh com rotação e detecção de reuso (reuso revoga a família), sem concessão de senha.
# Limite por IP e por endpoint (token e revogação do OAuth), "quantidade/sec|min|hour".
OAUTH_LIMITE_TOKEN = env("OAUTH_LIMITE_TOKEN", "30/min")

OAUTH2_PROVIDER = {
    "OAUTH2_VALIDATOR_CLASS": "apps.api.oauth.Validador",
    "SCOPES": {
        "perfil": "Ver seu nome, e-mail e vínculos escolares.",
        "professor": "Atuar como professor(a): turmas, frequência, avaliações e notas.",
        "responsavel": "Acompanhar os estudantes sob sua responsabilidade.",
        "aluno": "Ver seu próprio boletim, frequência e calendário.",
    },
    "DEFAULT_SCOPES": ["perfil"],
    "PKCE_REQUIRED": True,
    "ACCESS_TOKEN_EXPIRE_SECONDS": env_int("OAUTH_ACCESS_TOKEN_SEGUNDOS", 900),
    "REFRESH_TOKEN_EXPIRE_SECONDS": env_int("OAUTH_REFRESH_TOKEN_SEGUNDOS", 60 * 60 * 24 * 30),
    "ROTATE_REFRESH_TOKEN": True,
    "REFRESH_TOKEN_REUSE_PROTECTION": True,
    "REFRESH_TOKEN_GRACE_PERIOD_SECONDS": 0,
    "ALLOWED_REDIRECT_URI_SCHEMES": ["https", "aprendix"],
    "ALLOW_URI_WILDCARDS": False,
    "AUTHORIZATION_CODE_EXPIRE_SECONDS": 60,
    "COMPLIANT_BCP_RFC9700_PKCE_METHOD": True,
    "COMPLIANT_BCP_RFC9700_PKCE_REQUIRED": True,
    "COMPLIANT_BCP_RFC9700_REFRESH_TOKEN": True,
    "COMPLIANT_BCP_RFC9700_REDIRECT_URI_SCHEME": True,
    "COMPLIANT_BCP_RFC9700_REDIRECT_URI_MATCHING": True,
    "COMPLIANT_BCP_RFC9700_IMPLICIT_GRANT": True,
    "COMPLIANT_BCP_RFC9700_PASSWORD_GRANT": True,
    "COMPLIANT_BCP_RFC9700_ACCESS_TOKEN_TRANSPORT": True,
    # Tokens só guardados como hash no banco; `iss` na resposta de autorização (RFC 9207).
    "COMPLIANT_BCP_RFC9700_TOKEN_STORAGE": True,
    "COMPLIANT_BCP_RFC9700_AUTHZ_RESPONSE_ISS": True,
}

# Aprendix IA: desligada por padrão. Só existe o provedor "simulado" (nenhum real contratado).
IA_HABILITADA = env_bool("IA_HABILITADA", False)
IA_PROVEDOR = env("IA_PROVEDOR", "simulado")
# Gemini (ADR 011): chave só por ambiente; modelo explícito (sem padrão, para não ficar defasado);
# o plano precisa ser declarado: "gratuito" ou "pago" (ver docs/IA.md sobre dados e menores).
# Chave mestra (Fernet) que cifra segredos guardados no banco (chave de IA do painel). Gere com:
#   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# Várias, separadas por vírgula (a primeira cifra; todas decifram) permitem rotação.
SEGREDOS_CHAVES = env_list("SEGREDOS_CHAVES", [])
GEMINI_API_KEY = env("GEMINI_API_KEY", "")
GEMINI_MODELO = env("GEMINI_MODELO", "")
GEMINI_PLANO = env("GEMINI_PLANO", "")
GEMINI_ACEITA_GRATUITO_EM_PRODUCAO = env_bool("GEMINI_ACEITA_GRATUITO_EM_PRODUCAO", False)

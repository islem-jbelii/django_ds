"""
Django settings for QueryForge project.

Environment variables (from .env):
    - DEBUG: Debug mode (default: False for production)
    - SECRET_KEY: Django secret key
    - ALLOWED_HOSTS: Comma-separated list of allowed hosts
    - DATABASE_URL: Database connection string
    - REDIS_URL: Redis connection string
    - GROQ_API_KEY: Groq API key
    - ANTHROPIC_API_KEY: Anthropic API key
    - LLM_DEFAULT_MODEL: Default model (default: llama-3.1-70b-versatile)
    - LLM_TIMEOUT: LLM request timeout (default: 30)
    - LLM_MAX_RETRIES: Max retry attempts (default: 3)
    - SEMANTIC_CACHE_ENABLED: Enable semantic caching (default: True)
    - SEMANTIC_CACHE_TTL: Cache TTL in seconds (default: 3600)
"""

import os
from pathlib import Path

import environ

# Environment setup
env = environ.Env(
    DEBUG=(bool, False),
    ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
)
environ.Env.read_env(os.path.join(Path(__file__).resolve().parent.parent.parent, ".env"))

# Build paths
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# Security
SECRET_KEY = env("SECRET_KEY", default="django-insecure-dev-key-only-for-development")
DEBUG = env("DEBUG")
ALLOWED_HOSTS = env("ALLOWED_HOSTS")
SECURE_SSL_REDIRECT = not DEBUG
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG

# Application definition
INSTALLED_APPS = [
    # Django core
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third-party
    "rest_framework",
    "rest_framework_simplejwt",
    "channels",
    "django_redis",
    # QueryForge apps
    "apps.instrumentation",
    "apps.guardrails",
    "apps.prompts",
    "apps.gateway",
    "apps.orchestration",
    "apps.api",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Database
DATABASES = {
    "default": env.db(
        "DATABASE_URL",
        default="sqlite:///db.sqlite3",
    )
}

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

# Internationalization
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# Static files
STATIC_URL = "/static/"
STATIC_ROOT = os.path.join(BASE_DIR, "staticfiles")

# Default primary key field type
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ─────────────────────────────────────────────────────────────────────
# REST Framework Configuration
# ─────────────────────────────────────────────────────────────────────

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_THROTTLE_CLASSES": [
        "apps.api.throttling.AuthenticatedUserRateThrottle",
        "apps.api.throttling.AnonymousUserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "user": "60/hour",  # Authenticated users: 60 requests/hour
        "anon": "10/hour",  # Anonymous: 10 requests/hour
    },
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    "EXCEPTION_HANDLER": "rest_framework.views.exception_handler",
}

# JWT Configuration
from datetime import timedelta

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(hours=1),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ALGORITHM": "HS256",
    "SIGNING_KEY": SECRET_KEY,
}

# ─────────────────────────────────────────────────────────────────────
# Django Channels Configuration
# ─────────────────────────────────────────────────────────────────────

ASGI_APPLICATION = "config.asgi.application"

CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            "hosts": [env("REDIS_URL", default="redis://127.0.0.1:6379/0")],
        },
    },
    # Fallback in-memory layer for development
    "in-memory": {
        "BACKEND": "channels.layers.InMemoryChannelLayer",
    },
}

# Redis URL (used by PromptRegistry, SemanticCache, etc.)
REDIS_URL = env("REDIS_URL", default="redis://127.0.0.1:6379/0")

# ─────────────────────────────────────────────────────────────────────
# Caching (Redis)
# ─────────────────────────────────────────────────────────────────────

CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": env("REDIS_URL", default="redis://127.0.0.1:6379/1"),
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
            "CONNECTION_POOL_KWARGS": {"max_connections": 50, "retry_on_timeout": True},
        },
    }
}

# Session cache backend
SESSION_ENGINE = "django.contrib.sessions.backends.cache"
SESSION_CACHE_ALIAS = "default"

# ─────────────────────────────────────────────────────────────────────
# LLM Configuration
# ─────────────────────────────────────────────────────────────────────

# API Keys (from environment)
GROQ_API_KEY = env("GROQ_API_KEY", default="")
ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY", default="")

# If running locally without keys, use placeholder values for testing
if not GROQ_API_KEY:
    GROQ_API_KEY = "gsk-placeholder-for-development"
if not ANTHROPIC_API_KEY:
    ANTHROPIC_API_KEY = "sk-placeholder-for-development"

# Ensure SDKs can read keys from environment variables
os.environ.setdefault("GROQ_API_KEY", GROQ_API_KEY)
os.environ.setdefault("ANTHROPIC_API_KEY", ANTHROPIC_API_KEY)

# LLM Runtime Configuration
LLM_DEFAULT_MODEL = env("LLM_DEFAULT_MODEL", default="llama-3.1-70b-versatile")
LLM_TIMEOUT = env.int("LLM_TIMEOUT", default=30)
LLM_MAX_RETRIES = env.int("LLM_MAX_RETRIES", default=3)
LLM_MAX_TOKENS = env.int("LLM_MAX_TOKENS", default=2048)
LLM_TEMPERATURE = env.float("LLM_TEMPERATURE", default=0.7)

# Semantic Caching
SEMANTIC_CACHE_ENABLED = env.bool("SEMANTIC_CACHE_ENABLED", default=True)
SEMANTIC_CACHE_TTL = env.int("SEMANTIC_CACHE_TTL", default=3600)  # 1 hour
SEMANTIC_CACHE_SIMILARITY_THRESHOLD = env.float("SEMANTIC_CACHE_SIMILARITY_THRESHOLD", default=0.95)

# ─────────────────────────────────────────────────────────────────────
# Logging Configuration
# ─────────────────────────────────────────────────────────────────────

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "[{levelname}] {asctime} {name} {funcName}:{lineno} - {message}",
            "style": "{",
            "datefmt": "%Y-%m-%d %H:%M:%S",
        },
        "simple": {
            "format": "[{levelname}] {asctime} {name} - {message}",
            "style": "{",
            "datefmt": "%H:%M:%S",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "simple" if DEBUG else "verbose",
        },
        "file": {
            "class": "logging.FileHandler",
            "filename": os.path.join(BASE_DIR, "logs", "queryforge.log"),
            "formatter": "verbose",
        },
    },
    "loggers": {
        "django": {
            "handlers": ["console", "file"],
            "level": "INFO" if DEBUG else "WARNING",
            "propagate": False,
        },
        "apps": {
            "handlers": ["console", "file"],
            "level": "DEBUG" if DEBUG else "INFO",
            "propagate": False,
        },
        "rest_framework": {
            "handlers": ["console"],
            "level": "DEBUG" if DEBUG else "INFO",
            "propagate": False,
        },
    },
}

# Create logs directory if it doesn't exist
os.makedirs(os.path.join(BASE_DIR, "logs"), exist_ok=True)

"""
Django settings for development environment.

Extends base.py with development-friendly settings:
    - Debug mode enabled
    - Loose CORS and CSRF settings
    - Verbose logging
    - Local SQLite fallback
"""

from .base import *  # noqa: F401, F403
from pathlib import Path

# Security (relaxed for local development)
DEBUG = True
ALLOWED_HOSTS = ["*"]
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
CORS_ALLOW_ALL_ORIGINS = True

# Database (SQLite for quick local setup without Docker)
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": Path(__file__).resolve().parent.parent.parent / "db.sqlite3",
    }
}

# Use local in-memory cache in development/tests to avoid requiring a running Redis instance.
# This keeps tests hermetic and fast.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "queryforge-dev-cache",
    }
}

# Email backend (console emails in development)
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# Static files
STATIC_URL = "/static/"

# Installed apps (add debug toolbar)
INSTALLED_APPS = INSTALLED_APPS + [  # noqa: F405
    "debug_toolbar",
]

MIDDLEWARE = MIDDLEWARE + [  # noqa: F405
    "debug_toolbar.middleware.DebugToolbarMiddleware",
]

INTERNAL_IPS = [
    "127.0.0.1",
    "localhost",
]

# Logging (verbose in development)
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "[{levelname}] {asctime} {name}:{funcName}:{lineno} - {message}",
            "style": "{",
            "datefmt": "%H:%M:%S",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "DEBUG",
    },
}

# LLM Configuration (development defaults)
LLM_DEFAULT_MODEL = "gpt-4o-mini"  # Cheaper model for development
LLM_TIMEOUT = 60  # Longer timeout for development
SEMANTIC_CACHE_ENABLED = True

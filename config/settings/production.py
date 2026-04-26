"""
Django settings for production environment.

Extends base.py with production-hardened settings:
    - Debug mode disabled
    - Strict security headers
    - HTTPS enforcement
    - Limited logging
    - PostgreSQL database required
"""

from .base import *  # noqa: F401, F403

# Security (production hardened)
DEBUG = False
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31536000  # 1 year
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
X_FRAME_OPTIONS = "DENY"

# Database (PostgreSQL required in production)
# DATABASE_URL must be set in environment
# Example: postgresql://user:password@localhost:5432/queryforge

# Email backend (configured for production)
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = env("EMAIL_HOST", default="smtp.gmail.com")  # noqa: F405
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")

# Logging (warnings and errors only in production)
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "[{levelname}] {asctime} {name} - {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
        "file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": "/var/log/queryforge/queryforge.log",
            "maxBytes": 10485760,  # 10 MB
            "backupCount": 10,
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console", "file"],
        "level": "WARNING",
    },
    "apps": {
        "handlers": ["console", "file"],
        "level": "INFO",
        "propagate": False,
    },
}

# LLM Configuration (production optimized)
LLM_DEFAULT_MODEL = "gpt-4o"  # Faster, more capable model
LLM_TIMEOUT = 30  # Shorter timeout
LLM_MAX_RETRIES = 3
SEMANTIC_CACHE_ENABLED = True
SEMANTIC_CACHE_TTL = 3600  # 1 hour

# Trusted hosts (must be configured in environment)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["example.com"])  # noqa: F405

# Admin site configuration
ADMIN_URL = env("ADMIN_URL", default="admin/")  # Change from default in production  # noqa: F405

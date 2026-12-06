"""
Base settings shared by every environment.

Values that differ between machines (secrets, database URL, hosts) come from
environment variables via django-environ. See backend/.env.example.
"""

from datetime import timedelta
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env", overwrite=False)

SECRET_KEY = env(
    "DJANGO_SECRET_KEY", default="insecure-dev-only-key-change-me-0123456789abcdefghijklmnop"
)
DEBUG = env.bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

# ---------------------------------------------------------------------------
# Applications. Order matters only for readability: platform apps first.
# ---------------------------------------------------------------------------
DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]
THIRD_PARTY_APPS = [
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "drf_spectacular",
]
LOCAL_APPS = [
    "apps.core",
    "apps.accounts",
    "apps.organizations",
    "apps.audit",
    "apps.automation",
    "apps.idempotency",
    "apps.finance",
    "apps.inventory",
    "apps.crm",
    "apps.sales",
    "apps.procurement",
    "apps.hr",
    "apps.projects",
    "apps.integrations",
    "apps.ai_assistant",
    "apps.reports",
    "apps.demo",
]
INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    "apps.core.middleware.RequestIdMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "apps.core.middleware.SecurityHeadersMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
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

# ---------------------------------------------------------------------------
# Database: PostgreSQL only (we rely on row locks, partial indexes, triggers).
# ---------------------------------------------------------------------------
DATABASES = {
    "default": env.db(
        "DATABASE_URL", default="postgres://smartbiz:smartbiz@localhost:5432/smartbiz"
    )
}
DATABASES["default"]["ATOMIC_REQUESTS"] = False  # services own their transactions
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DB_CONN_MAX_AGE", default=60)
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Auth. The custom user model MUST be set before the first migration.
# ---------------------------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ---------------------------------------------------------------------------
# i18n. The *server* runs in UTC. Each organization has its own timezone,
# locale and currency stored on the Organization row; nothing country-specific
# is hard-coded here.
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# Generated files (report exports). Served only through signed, expiring download links.
# Security headers (also see SecurityHeadersMiddleware and prod.py)
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
MEDIA_ROOT = env.path("MEDIA_ROOT", default=BASE_DIR / "media")
MEDIA_URL = "media/"
REPORT_EXPORT_LINK_MAX_AGE = 15 * 60  # seconds a download link stays valid
REPORT_EXPORT_KEEP_DAYS = 7

# ---------------------------------------------------------------------------
# Django REST Framework
# ---------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.StandardPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "apps.core.exception_handler.api_exception_handler",
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "60/min",
        "user": env("API_USER_THROTTLE", default="600/min"),
        "login": "5/min",
        "register": "5/min",
        "password_reset": "5/min",
        "ai_assistant": "20/min",
    },
    "COERCE_DECIMAL_TO_STRING": True,
    "DATETIME_FORMAT": "%Y-%m-%dT%H:%M:%SZ",
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "SmartBiz ERP API",
    "DESCRIPTION": "Multi-tenant ERP API. Send X-Organization-ID on tenant endpoints.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "SCHEMA_PATH_PREFIX": "/api/v1",
    "ENUM_NAME_OVERRIDES": {
        "OrganizationStatusEnum": "apps.organizations.models.OrganizationStatus",
        "MembershipStatusEnum": "apps.organizations.models.MembershipStatus",
        "OrderStatusEnum": "apps.sales.models.SOStatus",
        "DocumentStatusEnum": "apps.sales.models.DocStatus",
        "QuotationStatusEnum": "apps.sales.models.QuoteStatus",
        "ProjectStatusEnum": "apps.projects.models.ProjectStatus",
        "TaskStatusEnum": "apps.projects.models.TaskStatus",
        "ExportStatusEnum": "apps.reports.models.ExportStatus",
        "ProjectMemberRoleEnum": "apps.projects.models.MemberRole",
    },
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=10),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
}
# Refresh token cookie (decision D3): HttpOnly, scoped to the auth path.
REFRESH_COOKIE_NAME = "smartbiz_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth/"
REFRESH_COOKIE_SECURE = env.bool("REFRESH_COOKIE_SECURE", default=True)
REFRESH_COOKIE_SAMESITE = env("REFRESH_COOKIE_SAMESITE", default="Strict")

CORS_ALLOWED_ORIGINS = env.list("CORS_ALLOWED_ORIGINS", default=["http://localhost:5173"])
CORS_ALLOW_CREDENTIALS = True
from corsheaders.defaults import default_headers  # noqa: E402

CORS_ALLOW_HEADERS = (*default_headers, "x-organization-id", "idempotency-key", "x-request-id")
CORS_EXPOSE_HEADERS = ["X-Request-ID"]
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=["http://localhost:5173"])

# ---------------------------------------------------------------------------
# Cache, Celery
# ---------------------------------------------------------------------------
REDIS_URL = env("REDIS_URL", default="redis://localhost:6379/0")
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_URL,
    }
}
CELERY_BROKER_URL = env("CELERY_BROKER_URL", default=REDIS_URL)
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", default=REDIS_URL)
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TIMEZONE = "UTC"
CELERY_TASK_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_BEAT_SCHEDULE = {
    "automation-dispatch-outbox": {"task": "automation.dispatch_outbox", "schedule": 10.0},
    "automation-retry-deliveries": {"task": "automation.retry_due_deliveries", "schedule": 30.0},
    # Hourly; each job checks the organization's local time / dedupes per day or stage.
    "finance-overdue-invoices": {"task": "finance.emit_overdue_invoice_events", "schedule": 3600.0},
    "reports-daily-summaries": {"task": "reports.emit_daily_summaries", "schedule": 3600.0},
    "reports-purge-old-exports": {"task": "reports.purge_old_exports", "schedule": 86400.0},
    "sales-expire-quotations": {"task": "sales.expire_quotations", "schedule": 3600.0},
}

# ---------------------------------------------------------------------------
# Automation (n8n) and AI assistant (Phase 6)
# ---------------------------------------------------------------------------
# Fernet key for secrets at rest; derived from SECRET_KEY when empty (dev only).
FIELD_ENCRYPTION_KEY = env("FIELD_ENCRYPTION_KEY", default="")
AUTOMATION_DISPATCH_ON_COMMIT = env.bool("AUTOMATION_DISPATCH_ON_COMMIT", default=True)
AUTOMATION_ALLOW_HTTP = env.bool("AUTOMATION_ALLOW_HTTP", default=False)  # https only in prod
AI_PROVIDER = env("AI_PROVIDER", default="gemini")  # gemini | local (offline) | openai
# Google Gemini via the official google-genai SDK. The key is read from the environment only.
GEMINI_API_KEY = env("GEMINI_API_KEY", default="")
GEMINI_MODEL = env("GEMINI_MODEL", default="gemini-3.8-flash")
AI_TIMEOUT_SECONDS = env.float("AI_TIMEOUT_SECONDS", default=30)
# When Gemini is unreachable (or no key is set), answer from the offline adapter instead of failing.
AI_FALLBACK_TO_LOCAL = env.bool("AI_FALLBACK_TO_LOCAL", default=True)
AI_MODEL = env("AI_MODEL", default="")  # openai only
AI_API_KEY = env("AI_API_KEY", default="")  # openai only
AI_TEMPERATURE = env.float("AI_TEMPERATURE", default=0.2)
AI_MAX_OUTPUT_TOKENS = env.int("AI_MAX_OUTPUT_TOKENS", default=1024)
AI_DAILY_TOKEN_QUOTA = env.int("AI_DAILY_TOKEN_QUOTA", default=200_000)  # per organization
AI_USER_DAILY_TOKEN_QUOTA = env.int("AI_USER_DAILY_TOKEN_QUOTA", default=50_000)  # per user

# ---------------------------------------------------------------------------
# Email (Mailpit locally)
# ---------------------------------------------------------------------------
EMAIL_BACKEND = env("EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", default="localhost")
EMAIL_PORT = env.int("EMAIL_PORT", default=1025)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="SmartBiz ERP <no-reply@smartbiz.local>")
FRONTEND_URL = env("FRONTEND_URL", default="http://localhost:5173")

# ---------------------------------------------------------------------------
# Logging: one JSON object per line, with the request id attached.
# ---------------------------------------------------------------------------
LOG_LEVEL = env("LOG_LEVEL", default="INFO")
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"request_id": {"()": "apps.core.logging.RequestIdFilter"}},
    "formatters": {"json": {"()": "apps.core.logging.JsonFormatter"}},
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json",
            "filters": ["request_id"],
        }
    },
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
    "loggers": {
        "django.db.backends": {"level": "WARNING"},
    },
}

IDEMPOTENCY_TTL_HOURS = 24

from .base import *  # noqa: F403
from .base import INSTALLED_APPS, REST_FRAMEWORK

DEBUG = False
# Fast hashing in tests only; production keeps Argon2.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
# A test-only app with a concrete TenantModel subclass to test tenancy helpers.
INSTALLED_APPS = [*INSTALLED_APPS, "tests.tenancy_testapp"]
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
REFRESH_COOKIE_SECURE = True
LOGGING = {"version": 1, "disable_existing_loggers": False}
REST_FRAMEWORK = {
    **REST_FRAMEWORK,
    "DEFAULT_THROTTLE_RATES": {
        **REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"],  # type: ignore[dict-item]
        "anon": "10000/min",
        "user": "10000/min",
        "ai_assistant": "10000/min",
    },
}
AUTOMATION_DISPATCH_ON_COMMIT = False
AUTOMATION_ALLOW_HTTP = True
AI_PROVIDER = ""
GEMINI_API_KEY = ""  # never call the real API from tests
FIELD_ENCRYPTION_KEY = ""

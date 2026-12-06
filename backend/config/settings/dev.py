from .base import *  # noqa: F403
from .base import env

DEBUG = env.bool("DJANGO_DEBUG", default=True)
# Local http://localhost has no TLS, so the refresh cookie cannot be Secure here.
REFRESH_COOKIE_SECURE = env.bool("REFRESH_COOKIE_SECURE", default=False)
# SameSite=Lax lets the Vite proxy (same site, different port) send it.
REFRESH_COOKIE_SAMESITE = env("REFRESH_COOKIE_SAMESITE", default="Lax")
# Local n8n runs on http://localhost:5678, so allow plain-http webhook targets here.
AUTOMATION_ALLOW_HTTP = env.bool("AUTOMATION_ALLOW_HTTP", default=True)
# Without a provider key, the offline keyword assistant keeps the chat usable in dev.

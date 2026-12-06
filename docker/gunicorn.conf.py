"""Gunicorn settings for the production API (Phase 8). Every value can be overridden by env."""

import multiprocessing
import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
# Sync workers: the API is mostly short database requests. 2 x CPU + 1 is Gunicorn's guidance,
# capped so a small container doesn't open more Postgres connections than it can serve.
workers = int(os.environ.get("WEB_CONCURRENCY", min(multiprocessing.cpu_count() * 2 + 1, 8)))
threads = int(os.environ.get("GUNICORN_THREADS", "1"))
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "60"))  # AI calls time out at 30 s
graceful_timeout = 30
keepalive = 5
max_requests = 1000  # recycle workers to cap slow memory growth
max_requests_jitter = 100
accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")
forwarded_allow_ips = os.environ.get("FORWARDED_ALLOW_IPS", "*")  # behind the platform's proxy

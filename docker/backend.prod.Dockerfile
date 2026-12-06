# Production image for the API, Celery worker and beat (Phase 8).
# Build: docker build -f docker/backend.prod.Dockerfile -t smartbiz-backend .
# Stage 1 resolves and builds every wheel; stage 2 installs only those wheels (no pip
# network access, no build tools) and runs as a non-root user.
FROM python:3.13-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY backend/requirements /requirements
# Behind a TLS-inspecting proxy, pass its CA: docker build --secret id=ca,src=ca.crt ...
RUN --mount=type=secret,id=ca,required=false \
    if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; \
    pip wheel --wheel-dir /wheels -r /requirements/prod.txt

FROM python:3.13-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=config.settings.prod PORT=8000
RUN groupadd --system app && useradd --system --gid app --home /app --shell /usr/sbin/nologin app
COPY --from=build /wheels /wheels
RUN pip install --no-cache-dir --no-index --find-links=/wheels /wheels/* && rm -rf /wheels
WORKDIR /app
COPY --chown=app:app backend/ .
COPY --chown=app:app docker/gunicorn.conf.py /app/gunicorn.conf.py
# collectstatic needs settings but no real secrets or database.
RUN DJANGO_SECRET_KEY=build-only FIELD_ENCRYPTION_KEY=build-only DJANGO_ALLOWED_HOSTS=localhost \
    python manage.py collectstatic --noinput \
    && mkdir -p /app/media && chown -R app:app /app/media /app/staticfiles
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/health/live/', timeout=4)"
# Web by default. Worker: celery -A config worker -l info.
# Beat: celery -A config beat -l info -s /tmp/celerybeat-schedule (the app user cannot write /app).
CMD ["gunicorn", "config.wsgi", "-c", "/app/gunicorn.conf.py"]

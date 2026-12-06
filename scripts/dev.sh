#!/usr/bin/env bash
# Run the stack without Docker (Postgres 16 and Redis installed locally).
set -euo pipefail
cd "$(dirname "$0")/.."
(cd backend && .venv/bin/python manage.py migrate --noinput)
(cd backend && .venv/bin/python manage.py runserver 0.0.0.0:8000) &
(cd backend && .venv/bin/celery -A config worker -l warning) &
(cd frontend && npx vite --port 5173) &
wait

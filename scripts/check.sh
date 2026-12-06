#!/usr/bin/env bash
# Runs every quality gate: the same checks a CI pipeline would run.
set -euo pipefail
cd "$(dirname "$0")/.."
echo "== backend: ruff, mypy, import boundaries, tests =="
(cd backend && .venv/bin/ruff check . && .venv/bin/ruff format --check . \
  && .venv/bin/mypy apps config && .venv/bin/lint-imports \
  && .venv/bin/python manage.py makemigrations --check --dry-run \
  && .venv/bin/python manage.py spectacular --validate --fail-on-warn --file /dev/stdout >/dev/null \
  && .venv/bin/python -m pytest -p no:warnings --cov --cov-report=term-missing:skip-covered)
echo "== frontend: lint, types, tests, build =="
(cd frontend && npx oxlint src e2e && npx prettier --check src e2e && npm run typecheck && npx vitest run && npm run build)

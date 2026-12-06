#!/usr/bin/env bash
# Browser smoke tests (Playwright) against a running stack with the demo data.
#   scripts/dev.sh &                      # API on :8000, Vite on :5173
#   backend/.venv/bin/python backend/manage.py seed_demo --password 'Demo-pass-2026'
#   scripts/e2e.sh                        # E2E_BASE_URL=http://localhost:8080 for the prod stack
# First run on a new machine: (cd frontend && npx playwright install chromium)
set -euo pipefail
cd "$(dirname "$0")/../frontend"
npx playwright test -c e2e --trace off "$@"

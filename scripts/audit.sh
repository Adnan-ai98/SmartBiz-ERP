#!/usr/bin/env bash
# Dependency vulnerability scan (security checklist): Python requirements and npm packages.
set -euo pipefail
cd "$(dirname "$0")/.."
echo "== pip-audit (production requirements)"
backend/.venv/bin/pip-audit --requirement backend/requirements/prod.txt --progress-spinner off
echo "== pip-audit (development requirements)"
backend/.venv/bin/pip-audit --requirement backend/requirements/dev.txt --progress-spinner off
echo "== npm audit"
(cd frontend && npm audit --audit-level=low)

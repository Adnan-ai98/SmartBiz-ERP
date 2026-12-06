#!/usr/bin/env bash
# Copy source + local git history (no venv/node_modules/builds) to the
# persistent project folder, replacing the previous copy.
set -euo pipefail
cd "$(dirname "$0")/.."
DEST=/mnt/project-files/smartbiz-erp/app
TMP="$DEST.tmp.$$"
mkdir -p "$TMP"
tar -c \
  --exclude=.venv --exclude=node_modules --exclude=dist --exclude=__pycache__ \
  --exclude=.pytest_cache --exclude=.mypy_cache --exclude=.ruff_cache --exclude=.coverage \
  --exclude=.env --exclude='*.log' --exclude=staticfiles --exclude='*.tsbuildinfo' \
  . | tar -x -C "$TMP"
rm -rf "$DEST"
mv "$TMP" "$DEST"

#!/usr/bin/env bash
# Restore a dump made by scripts/backup.sh into a database (docs/runbooks/RESTORE.md).
#   TARGET_DATABASE_URL=postgres://user:pass@host:5432/smartbiz_restore scripts/restore.sh backups/smartbiz-....dump
# The target database must exist and should be empty. Refuses to run against DATABASE_URL
# unless RESTORE_OVER_LIVE=yes, so a drill can't overwrite the live database by mistake.
set -euo pipefail
dump="${1:?usage: restore.sh <dump file>}"
: "${TARGET_DATABASE_URL:?set TARGET_DATABASE_URL}"
if [[ "${TARGET_DATABASE_URL}" == "${DATABASE_URL:-}" && "${RESTORE_OVER_LIVE:-}" != "yes" ]]; then
  echo "refusing: TARGET_DATABASE_URL is the live DATABASE_URL (set RESTORE_OVER_LIVE=yes to force)" >&2
  exit 2
fi
if [[ -f "$dump.sha256" ]]; then
  (cd "$(dirname "$dump")" && sha256sum --check --quiet "$(basename "$dump").sha256")
fi
if [[ "$dump" == *.age ]]; then
  : "${BACKUP_AGE_IDENTITY:?set BACKUP_AGE_IDENTITY (path to the age private key)}"
  plain="$(mktemp)"
  trap 'rm -f "$plain"' EXIT
  age --decrypt --identity "$BACKUP_AGE_IDENTITY" --output "$plain" "$dump"
  dump="$plain"
fi
pg_restore --no-owner --no-privileges --exit-on-error --single-transaction \
  --dbname="$TARGET_DATABASE_URL" "$dump"
echo "restored into $(echo "$TARGET_DATABASE_URL" | sed -E 's#//[^@]*@#//***@#')"

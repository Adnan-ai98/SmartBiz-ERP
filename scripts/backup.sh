#!/usr/bin/env bash
# Logical backup of the SmartBiz database (DATABASE_SCHEMA §16).
#   DATABASE_URL=postgres://user:pass@host:5432/db scripts/backup.sh [output-dir]
# Writes smartbiz-YYYYmmdd-HHMMSS.dump (pg_dump custom format) plus a .sha256 file.
# Set BACKUP_AGE_RECIPIENT (an age public key) to encrypt the dump; the plain file is removed.
# Keeps the newest BACKUP_KEEP (default 8) dumps in the directory.
set -euo pipefail
: "${DATABASE_URL:?set DATABASE_URL}"
out_dir="${1:-backups}"
keep="${BACKUP_KEEP:-8}"
mkdir -p "$out_dir"
stamp="$(date -u +%Y%m%d-%H%M%S)"
file="$out_dir/smartbiz-$stamp.dump"

pg_dump --format=custom --compress=6 --no-owner --no-privileges --file="$file" "$DATABASE_URL"
pg_restore --list "$file" > /dev/null   # fails if the archive is unreadable

if [[ -n "${BACKUP_AGE_RECIPIENT:-}" ]]; then
  age --recipient "$BACKUP_AGE_RECIPIENT" --output "$file.age" "$file"
  rm -f "$file"
  file="$file.age"
fi
(cd "$out_dir" && sha256sum "$(basename "$file")" > "$(basename "$file").sha256")

# Retention: delete older dumps beyond the newest $keep.
ls -1t "$out_dir"/smartbiz-*.dump* 2>/dev/null | grep -v '\.sha256$' | tail -n +"$((keep + 1))" |
  while read -r old; do rm -f "$old" "$old.sha256"; done

echo "backup written: $file ($(du -h "$file" | cut -f1))"

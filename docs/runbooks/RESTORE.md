# Backup and restore runbook

SmartBiz keeps every tenant in one PostgreSQL database, so a restore is always the whole
database. A single organization's data can be exported separately by its owner
(Reports → Export all organization data, a ZIP of CSV files).

## Backups

`scripts/backup.sh` writes a `pg_dump --format=custom` file plus a SHA-256 checksum, checks
that the archive can be read, and keeps the newest `BACKUP_KEEP` (default 8) dumps.

```bash
DATABASE_URL=postgres://smartbiz:...@db-host:5432/smartbiz \
BACKUP_AGE_RECIPIENT=age1...      # optional: encrypt with this age public key
scripts/backup.sh /var/backups/smartbiz
```

Recommended schedule (DATABASE_SCHEMA §16): the hosting provider's daily snapshots, plus
this logical dump weekly, encrypted, copied off the server and kept 8 weeks. Keep the age
private key somewhere other than the backups.

The script needs `pg_dump`/`pg_restore` 16 on the machine that runs it. Without them, run it
inside the Postgres image:
`docker run --rm --network host -e DATABASE_URL -v "$PWD:/w" -w /w postgres:16 scripts/backup.sh backups`.

## Restore

1. **Pick the dump** and confirm the checksum file is next to it.
2. **Create an empty database** to restore into (never restore over the live one during a
   drill):
   `createdb -O smartbiz smartbiz_restore`
3. **Restore.** It runs in one transaction, so it either completes or leaves the target empty:

   ```bash
   TARGET_DATABASE_URL=postgres://smartbiz:...@localhost:5432/smartbiz_restore \
   BACKUP_AGE_IDENTITY=~/keys/smartbiz-backup.key   # only for .age files
   scripts/restore.sh /var/backups/smartbiz/smartbiz-20261204-083538.dump.age
   ```

   The script refuses to write to the database in `DATABASE_URL` unless
   `RESTORE_OVER_LIVE=yes` is set.
4. **Check the restored database** with the app pointed at it:

   ```bash
   cd backend
   DATABASE_URL=postgres://...smartbiz_restore .venv/bin/python manage.py migrate --check
   DATABASE_URL=postgres://...smartbiz_restore .venv/bin/python manage.py shell -c \
     "from apps.organizations.models import Organization as O; from apps.finance.selectors import trial_balance as tb; print([(o.name, tb(o)['balanced']) for o in O.objects.all()])"
   ```

   Every organization's trial balance must balance.
5. **Switch over** (real incident only): stop the web, worker and beat services, point
   `DATABASE_URL` at the restored database (or rename databases), start the services, check
   `/health/ready/`, sign in and open the dashboard.
6. **After a restore**, anything written after the dump is gone. Webhook deliveries and
   n8n workflows may run again for events after the dump; n8n drops events it has already
   handled by `event_id`.

## Drill log

| Date | Dump | Result |
|---|---|---|
| 2026-12-04 | Development database, 12 MB age-encrypted custom dump of 261,011 rows in 92 tables (four organizations including the 20k-invoice performance org). Backup 1.4 s, restore 2.8 s. | Row counts identical in all 92 tables; `migrate --check` clean; all four trial balances balanced; the posted-journal immutability trigger still rejects updates in the restored copy. |

A drill against a production backup restored into staging is still to be done once the app
is hosted (Phase 8 exit criterion).

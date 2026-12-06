# 0015 Report registry and signed export links

**Status:** accepted (2026-12-04).

**Decision.**
- Each standard report is a registry entry (`apps/reports/registry.py`) with its
  permissions, parameters and a builder returning columns, rows and totals. One endpoint
  per report at `/api/v1/reports/<slug>/`; `?export=csv` downloads the same data.
- Large exports run in Celery. The finished file is downloaded through a signed,
  15-minute link (`REPORT_EXPORT_LINK_MAX_AGE`), because a browser download can't send
  the in-memory access token. Files are deleted after `REPORT_EXPORT_KEEP_DAYS` (7).
- CSV cells that start with `=`, `+`, `-` or `@` are prefixed so spreadsheets don't run
  them.
- The full organization export (ADM-11) is owner-only and leaves out every column whose
  name suggests a secret (secret, hash, token, password, encrypted, signing).

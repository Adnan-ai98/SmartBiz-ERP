# Security review (Phase 7)

Checked on 2026-12-04 against SYSTEM_ARCHITECTURE §9. "Verified" means there is code
and, where noted, an automated test. Items that depend on hosting are marked as such,
because deployment is outside this milestone.

## Controls

| Area | Control | Status | Where |
|---|---|---|---|
| Transport | HTTPS redirect, HSTS, secure cookies | Verified in settings | `config/settings/prod.py` (`SECURE_SSL_REDIRECT`, `SECURE_HSTS_SECONDS`, secure session, CSRF and refresh cookies) |
| Edge | CORS allow-list | Verified | `CORS_ALLOWED_ORIGINS` (env, default the Vite origin) |
| Edge | Rate limits: login 5/min, API 600/min/user, AI 20/min/user, API keys 300/min | Verified, tested | DRF throttles in Redis; `API_USER_THROTTLE` lets a load test raise the user limit |
| Edge | Security headers | Verified, tested | `apps/core/middleware.py`: CSP (`default-src 'none'; frame-ancestors 'none'` on the API), `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: same-origin`, COOP, CORP, Permissions-Policy, `Cache-Control: no-store` on `/api/`. Test: `apps/core/tests/test_security_headers.py` |
| Edge | CSP for the React app | Hosting | The SPA is static files; its CSP header must be set by the static host. Recommended value is in the README. |
| AuthN | Argon2 password hashing | Verified | `PASSWORD_HASHERS` |
| AuthN | JWT access 10 min, refresh 7 days, rotated and blacklisted | Verified, tested | `SIMPLE_JWT` |
| AuthN | Refresh cookie HttpOnly, SameSite=Strict, needs `X-Requested-With` | Verified, tested | `apps/accounts/tokens.py`, `RefreshView` |
| AuthN | Failed logins logged, generic error | Verified | `apps/accounts/services.py` |
| AuthN | API keys stored as SHA-256, prefix shown, scoped, revocable, optional IP list and expiry | Verified, tested | `apps/integrations` |
| AuthZ | Membership check and RBAC on every tenant endpoint | Verified, tested | `TenantScopedViewSet` (an action without `required_permissions` is denied) |
| AuthZ | Tenant isolation | Verified, tested | `tests/test_tenant_isolation.py` covers every tenant URL; new URLs must be added or the test fails |
| Data | Decimal money, DB check constraints | Verified | models and migrations |
| Data | Posted journals, payroll and stock movements immutable | Verified, tested | Postgres triggers |
| Data | Append-only audit log | Verified, tested | `apps.audit` |
| Data | Webhook secrets encrypted at rest | Verified | Fernet with `FIELD_ENCRYPTION_KEY`; production now refuses to start without it (it no longer falls back to a key derived from `SECRET_KEY`) |
| Data | Encrypted backups, least-privilege DB user | Partly | `scripts/backup.sh` writes a custom-format dump and can encrypt it with `age` or `gpg`; the least-privilege role is a hosting task |
| Ops | Secrets only in env vars | Verified | `.env` is git-ignored; `GEMINI_API_KEY`, `DJANGO_SECRET_KEY`, `FIELD_ENCRYPTION_KEY` have no defaults in production; tests check the Gemini key is never logged |
| Ops | Dependency scanning | Verified locally | `scripts/audit.sh`: pip-audit (prod and dev requirements) and npm audit report no known vulnerabilities on 2026-12-04. Dependabot is a GitHub setting (out of scope) |
| Ops | Sentry without personal data | Verified in settings | `send_default_pii=False`, off unless `SENTRY_DSN` is set |

## Threats

| Threat | Result |
|---|---|
| Cross-tenant access (IDOR) | Covered by the isolation harness (foreign org header, foreign ids in own org) and UUIDs. RLS was evaluated and not adopted for v1, see `adr/0013-row-level-security.md`. |
| Brute force | Login and registration throttled per IP; Argon2; failures logged. |
| XSS stealing tokens | Access token only in memory, refresh token HttpOnly; React escapes output; no `dangerouslySetInnerHTML` in the app. |
| CSRF | Normal calls use a Bearer header; the refresh cookie is SameSite=Strict and needs a custom header. |
| SQL injection | ORM only. The only raw SQL outside migrations is the fixed `SELECT 1` health check. |
| Mass assignment | Input serializers list their fields; organization, status and totals are set by services. |
| Tampering with posted financials | Service checks plus database triggers. |
| Webhook spoofing and replay | HMAC-SHA256 over `"{timestamp}.{body}"`, 5-minute window, event-id de-duplication in n8n; inbound POSTs need a signature and an `Idempotency-Key`. |
| CSV injection | Report and export cells starting with `= + - @` are prefixed with `'`. Tested. |
| Leaked export links | Links are signed, expire after 15 minutes and only point to the requester's own file; files are purged after 7 days. |
| LLM prompt injection | Tools are read-only, declared only if the user holds the permission, re-checked when called, and scoped to the active organization. A model cannot reach another tenant's data because no tool can. |
| Secret leakage in exports | The organization export drops columns named like secrets; tested. |
| Data loss | Backup and restore scripts with a local restore drill (`docs/runbooks/RESTORE.md`). Managed snapshots are a hosting task. |

## Open items

- CSP and HSTS for the frontend host, the least-privilege database role, managed backups,
  uptime monitoring and Dependabot belong to deployment, which was out of scope.
- `django-axes`-style account lockout was not added; throttling and logging are in place.

# SmartBiz ERP — application code

Multi-tenant ERP built with Django + DRF, PostgreSQL, Celery/Redis and a React + TypeScript SPA.
The approved design documents live one folder up (`../docs/`). This folder is the working code.

## Status

| Phase | Scope | Status |
|-------|-------|--------|
| 1 | Foundation: settings, core utilities, custom User, Organization, Membership, NumberSequence, TenantModel, frontend shell | ✅ Done |
| 2 | Auth (JWT + HttpOnly refresh cookie), registration, password reset, RBAC (roles, permissions, invitations), audit log, admin UI | ✅ Done |
| 3 | Finance core (double-entry ledger, periods, tax rates, payment methods, trial balance), Inventory (weighted average stock ledger, warehouses, adjustments, transfers, valuation, reconciliation), CRM (customers, contacts, leads, pipeline, activities) | ✅ Done |
| 4 | Sales (order → partial deliveries with COGS → invoices → payments, returns, credit notes) and procurement (suppliers, PO → partial receipts → bills with three-way match → payments), idempotent posting, AR/AP/GRNI reconciliation | ✅ Done |
| 5 | Finance completion (profit & loss, balance sheet, AR/AP aging), HR (departments, employees, leave with balances and manager approval, self-service), payroll (salary components and structures, proration, unpaid leave, approve → post → pay), purchase requests | ✅ Done |
| 6 | Outbound webhooks (outbox, HMAC signing, retries, dead letters), API keys and the inbound n8n API (HMAC + idempotency), six n8n workflows, overdue and daily-summary events, AI assistant (permission-checked tools, provider adapters, forecasting, reorder advice, usage quota) | ✅ Done |
| 7 | Dashboard (KPIs and charts by permission), 12 standard reports with CSV and background exports, owner's full data export, sales quotations, projects (Kanban tasks, members, time entries), Gemini AI provider, hardening (security headers, N+1 guard, load test, security review, RLS decision) | ✅ Done |
| 8 | Production images (multi-stage, non-root), Gunicorn and nginx config, WhiteNoise, Sentry hook, backup and restore scripts with a drill, two demo organizations, ADRs and runbooks. Hosting (Render, Vercel, domains, CI deploy) was out of scope for this milestone. | ✅ Done (local) |

Business decisions D11 and D12 were approved on 2026-12-04 and are implemented (details in [ADR 0011](docs/adr/0011-d11-d12-policies.md)):

- **D11, purchase price variance**: a supplier bill priced differently from the goods receipt clears GRNI at the receipt cost; the variance for stock still on hand revalues inventory (weighted average), the rest goes to Purchase Price Variance. Up to the organization's tolerance (default 5%) it posts automatically; above it, a user with `procurement.approve_price_variance` who did not create or last edit the bill must approve it first.
- **D12, invoicing stock**: stock lines can be invoiced only up to delivered minus already invoiced; services keep their rules. Checked when saving and again under row locks when posting.

Demo data (development and staging only): `cd backend && .venv/bin/python manage.py seed_demo --password 'Demo-pass-2026'` creates or fills two organizations through the real services:

- **Indus Traders**: PKR, Asia/Karachi, en-PK, fiscal year from July. Logins `owner@indus.test` and `viewer@indus.test` (read-only).
- **Hudson Supply Co**: USD, America/New_York, en-US, calendar year, the same scenario at 1/100 of the amounts. Logins `owner@hudson.test` and `viewer@hudson.test` (read-only).

Each gets products and stock, customers and leads, a purchase order received and billed, a sales order delivered, invoiced and part paid, departments, employees, leave, last month's payroll posted and paid, twelve weeks of service sales, quotations, two projects with a task board and time entries, and a paused sample webhook. Running it again skips what is already there. The individual seeders (`seed_demo_data`, `seed_demo_documents`, `seed_demo_hr`, `seed_demo_projects`) still work on their own with `--org-slug`, `--owner-email` and optional `--price-scale`.

`seed_volume_data --owner-email owner@indus.test` creates a separate large organization (5,000 customers, 2,000 products, 50,000 stock movements, 20,000 orders and invoices) for the load test in `docs/PERFORMANCE.md`.

### AI assistant and n8n

- The assistant uses **Google Gemini** through Google's official `google-genai` SDK, called only from the backend. See "Gemini API key" below. Without a key, or when Gemini times out, is rate limited or fails, the offline helper answers with the same permission-checked tools and the reply says so (`AI_FALLBACK_TO_LOCAL=true`). Each organization and user has a daily token quota (`AI_DAILY_TOKEN_QUOTA`, `AI_USER_DAILY_TOKEN_QUOTA`).
- n8n 2.48.4 runs in `docker compose` on port 5678. The six workflow exports and setup steps are in `automation/n8n-workflows/`; the live test against a real n8n is written up in `docs/N8N_VERIFICATION.md`. Webhooks to plain `http://` URLs are allowed only in development (`AUTOMATION_ALLOW_HTTP`).
- Background jobs (Celery beat): outbox dispatch every 10 s, delivery retries every 30 s, overdue-invoice and daily-summary events hourly, quotation expiry and export clean-up daily.

## Run it locally (without Docker)

Requirements: Python 3.13, Node 22, PostgreSQL 16, Redis 7, and [uv](https://docs.astral.sh/uv/).

```bash
# database (once)
createuser -s smartbiz; psql -c "ALTER ROLE smartbiz PASSWORD 'smartbiz'"; createdb -O smartbiz smartbiz

# backend
cd backend
uv venv .venv -p 3.13 && uv pip install --python .venv/bin/python -r requirements/dev.txt
cp .env.example .env                      # then add your GEMINI_API_KEY (see below)
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_demo --password 'Demo-pass-2026'
.venv/bin/python manage.py runserver      # http://localhost:8000
.venv/bin/celery -A config worker -l info # second terminal
.venv/bin/celery -A config beat -l info   # third terminal (scheduled jobs)

# frontend
cd ../frontend && npm install && npx vite # http://localhost:5173 (proxies /api to :8000)
```

`scripts/dev.sh` starts the API, a worker and Vite together. Sign in at http://localhost:5173 as `owner@indus.test` / `Demo-pass-2026`.

Useful URLs: API docs `http://localhost:8000/api/v1/docs/`, readiness `http://localhost:8000/health/ready/`, Django admin `http://localhost:8000/admin/`.

### Gemini API key

1. Create a key at https://aistudio.google.com/apikey.
2. Put it in `backend/.env` (git-ignored), never in code or the frontend:

   ```
   AI_PROVIDER=gemini
   GEMINI_API_KEY=your-key
   GEMINI_MODEL=gemini-3.8-flash      # any Flash model your key can use
   AI_TIMEOUT_SECONDS=30
   AI_FALLBACK_TO_LOCAL=true          # false: show an error instead of the offline answer
   ```

3. Restart `runserver`. Ask a question on the AI Assistant page. An answer from Gemini has no
   notice under it; an offline answer says why (no key, timeout, rate limit, provider error).

The key is read only by the backend, never logged, and never sent to the browser.

### Docker

- Development: `docker compose up --build` (Postgres, Redis, Mailpit, API, worker, beat, Vite, n8n).
- Production-like: `cp .env.prod.example .env.prod`, fill in the secrets, then
  `docker compose -f docker-compose.prod.yml --env-file .env.prod up --build` and open
  http://localhost:8080. This runs Gunicorn, Celery worker and beat from
  `docker/backend.prod.Dockerfile` and nginx with the built SPA from
  `docker/frontend.prod.Dockerfile`; migrations run first in their own container. Seed it
  with `docker compose -f docker-compose.prod.yml --env-file .env.prod exec backend python manage.py seed_demo --password '...'`.
- Behind a TLS-inspecting proxy, add `--secret id=ca,src=/path/to/ca.crt` to `docker build`.

The production-like stack was built and run in this environment on 2026-12-04 (sign-in, dashboard, reports and a strict CSP through nginx). The development compose file was only validated with `docker compose config`; its n8n and Mailpit images were run on their own for `docs/N8N_VERIFICATION.md`.

### Backups

`scripts/backup.sh` and `scripts/restore.sh`, with the runbook and drill log in `docs/runbooks/RESTORE.md`.

## Quality gate

`./scripts/check.sh` runs: ruff (lint + format), mypy, import-linter module boundaries, migration check, OpenAPI schema validation, pytest with coverage, then oxlint, prettier, TypeScript, Vitest and the production build. `scripts/e2e.sh` runs the Playwright smoke tests against a running dev stack, `scripts/audit.sh` the dependency audit, and `scripts/perf/loadtest.py` the load test.

## Layout

```
backend/
  config/            settings (base/dev/test/prod), urls, celery
  apps/core/         ids (UUIDv7), money, exceptions + error envelope, request-id, logging, health
  apps/accounts/     User model, login/refresh/logout, password reset/change, profile
  apps/organizations Organization, Membership, Role, Permission, Invitation, NumberSequence,
                     tenancy (TenantModel, TenantScopedViewSet), RBAC, admin API
  apps/audit/        append-only AuditLog (DB trigger blocks UPDATE/DELETE)
  apps/finance/      ledger, periods, tax, statements (P&L, balance sheet), aging maths
  apps/inventory/    products, warehouses, weighted-average stock ledger
  apps/crm/          customers, contacts, leads, pipeline, activities
  apps/sales/        orders, deliveries, invoices, payments, returns, AR aging, sales reports
  apps/procurement/  suppliers, POs, receipts, bills, payments, purchase requests, AP aging
  apps/hr/           departments, employees, leave, salary structures, payroll, self-service
  apps/automation/   outbox events, webhooks, deliveries, API keys, inbound events
  apps/integrations/ n8n inbound API and scheduled business events
  apps/ai_assistant/ conversations, tools, Gemini and offline adapters, forecasting
  apps/projects/     projects, members, Kanban tasks, time entries
  apps/reports/      dashboard KPIs and charts, report registry, CSV and background exports
  apps/demo/         development seed commands
  tests/             cross-tenant isolation harness, shared factories
frontend/src/
  lib/               apiClient, formatting, Intl helpers
  features/auth      AuthProvider, guards, PermissionGate
  features/admin     admin API hooks
  pages/             auth, dashboard, admin, inventory, finance, crm, sales,
                     procurement, hr, projects, reports, automation, assistant
e2e/                 Playwright smoke tests (scripts/e2e.sh)
docker/              dev and production Dockerfiles, gunicorn.conf.py, nginx.conf
docs/                changelog, ADRs, performance, security review, n8n verification, runbooks
automation/n8n-workflows/  six exported n8n workflows (no credentials)
```

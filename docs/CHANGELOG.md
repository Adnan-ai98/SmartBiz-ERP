# Changelog

## D11 and D12 business policies (2026-12-04)
- **D11, purchase price variance** (ADR 0011). Supplier bills priced differently from the goods receipt now post: GRNI cleared at receipt cost, the on-hand share of the variance revalues inventory through a quantity-0 revaluation movement linked to the bill's journal entry (weighted average recomputed), the sold or consumed share and any rounding go to Purchase Price Variance (5100). New `Organization.price_variance_tolerance_percent` (default 5, in organization settings); above it the bill needs `procurement.approve_price_variance` (Owner, Accountant; not Purchasing Officer) through `approve-variance` / `reject-variance`. Variance amount, percent, split, status, approver and comment are stored and audited. New events `procurement.price_variance_approval_requested` and `procurement.price_variance_decided`. Bill screen shows a variance panel, approve and reject actions, and the posted split.
- **D12, invoicing stock after delivery**. Stock lines are invoiceable only up to delivered (net of returns) minus invoiced; stock products need a delivered order line; services unchanged. Rejected at save (400) and at post under row locks (409 `invoice_exceeds_delivery` / `stock_invoice_requires_delivery`). Sales order screen shows a "Can invoice" column.
- **Separation of duties for D11**: whoever created or last edited a bill can't approve or reject its price variance, Owners included (403 `price_variance_self_approval`, enforced in the service). Bill API exposes `created_by` / `updated_by`; the screen hides the buttons from them.
- `decision_pending` is no longer raised anywhere; `GET /api/v1/meta/decisions/` reports both as approved with their resolution, and the dashboard only lists pending decisions.
- Migrations: `organizations.0003_price_variance_tolerance`, `procurement.0003_bill_price_variance`.
- Tests: 28 new D11 tests (7 on separation of duties) and 11 new D12 tests (including thread races), 6 new frontend tests; 819 backend, 56 frontend and 7 browser tests pass.

## Phase 8 — Deployment pieces and documentation (2026-12-04)
- **Production images** (`docker/backend.prod.Dockerfile`, `docker/frontend.prod.Dockerfile`): multi-stage, non-root (`app` user; nginx-unprivileged), wheels built in the first stage and installed offline in the second, `collectstatic` at build time, health check on `/health/live/`. `docker/gunicorn.conf.py` (workers from CPU count, capped at 8; 60 s timeout; worker recycling). `docker/nginx.conf` serves the SPA with a strict CSP and forwards `/api`, `/admin`, `/static` and `/health` to the backend, re-resolving it through Docker's DNS.
- **`docker-compose.prod.yml`**: migrate (runs first), Gunicorn API, Celery worker and beat, nginx, Postgres and Redis, secrets from `.env.prod` (example in `.env.prod.example`). Built and run here: sign-in, dashboard, reports and session refresh work through nginx with no CSP violations.
- **Production settings**: `FIELD_ENCRYPTION_KEY` and `DJANGO_ALLOWED_HOSTS` are now required (no fallback key derived from `SECRET_KEY`); `/health/` is exempt from the HTTPS redirect for container health checks. WhiteNoise, HSTS and Sentry (off unless `SENTRY_DSN`) were added in Phase 7.
- **Backups**: `scripts/backup.sh` (custom-format `pg_dump`, archive check, checksum, optional age encryption, retention) and `scripts/restore.sh` (checksum, decryption, single-transaction restore, refuses the live database). Runbook and drill log in `docs/runbooks/RESTORE.md`; the drill restored 261,011 rows with identical counts, balanced ledgers and working triggers.
- **Demo data**: `seed_demo --password ...` creates both demo organizations in one go: Indus Traders (PKR, Asia/Karachi, July fiscal year) and Hudson Supply Co (USD, America/New_York, calendar year, same scenario at 1/100 of the amounts via the seeders' new `--price-scale`), each with an owner and a read-only `viewer@` login.
- **Docs**: README (status, Gemini key setup, local, Docker and production-like runs), ADRs in `docs/adr/`, `docs/N8N_VERIFICATION.md`, `docs/PERFORMANCE.md`, `docs/SECURITY_REVIEW.md`, restore runbook.
- **Fixes found by running the stack**: `packaging` was missing from the requirements (Celery's Redis transport imports it; the worker crashed in the clean image); Celery beat could not write its schedule file as the non-root user; nginx kept a stale backend IP after the API container was recreated; Zod's `new Function` probe tripped the production CSP; the sample webhook seeder used an `http://` URL that production rejects.

Deviations from the design docs:
- Render services, Vercel, custom domains, the CI deploy pipeline, uptime monitoring and the managed backup schedule were not done: hosting, deployment and CI were out of scope for this milestone. The restore drill used the development database, not a production backup restored into staging.
- Screenshots live in the project files (`screenshots/`), not in the README; there are no GIFs.

## Phase 7 — Reporting, projects, Gemini and hardening (2026-12-04)
- **Gemini** is the AI provider (`apps/ai_assistant/gemini.py`), through Google's official `google-genai` SDK. Settings: `AI_PROVIDER=gemini` (default), `GEMINI_API_KEY`, `GEMINI_MODEL` (default `gemini-3.8-flash`), `AI_TIMEOUT_SECONDS`, `AI_FALLBACK_TO_LOCAL`. Tools are declared to Gemini only when the user holds their permission and are re-checked when called; quota is checked before every call. Timeouts, 429s, provider errors, invalid or blocked responses fall back to the offline helper with a visible notice (or return 503/429 when fallback is off). The key is never logged or sent to the browser. 19 tests with a fake SDK client cover success, tool calls, each failure type, permissions and quotas. No live Gemini call was made from this environment (no key here).
- **Sales quotations** (SAL-01): draft → sent → accepted/rejected/expired, validity date, daily expiry job; accepting creates a draft sales order with the same lines and links both ways.
- **Projects** (`apps.projects`, PRJ-01–04): projects with code, customer, manager, budget, dates and visibility (whole organization or members only); members; tasks with sub-tasks, assignee, priority, due date and a Kanban board (drag and drop or a "Move" menu, safe under concurrent moves); time entries (own entries, members only, no future dates, at most 24 h a day). Screens: projects, project board, my tasks, time.
- **Dashboard** (DSH-01–04): KPI cards (revenue, receivables with overdue, payables, low stock, open sales and purchase orders) and four charts (sales trend, top products, receivables aging, expenses by category), each shown only with its permission; date presets follow the organization's fiscal year; amounts in the organization's currency and locale.
- **Reports** (`apps.reports`, RPT-01–05): 12 standard reports (sales by period, product and customer; inventory valuation; stock ledger; purchases by supplier; AR and AP aging; trial balance; profit and loss; balance sheet; payroll summary) with permissions, date filters, totals and CSV download (formula cells escaped). Large exports run in the background with a signed 15-minute download link and are deleted after 7 days. The owner can export all organization data as a ZIP of CSVs without secrets (ADM-11). Daily summary endpoint for n8n.
- **Hardening**: security headers on every response (strict CSP on the API, frame and referrer policies, no caching of API responses); a test that fails when any list endpoint's query count grows with its rows (fixed five N+1 lists); load test on a 20,000-invoice tenant, two new indexes and a faster aging query, all 36 endpoints within NFR-07 (`docs/PERFORMANCE.md`); security review against §9 (`docs/SECURITY_REVIEW.md`); Row-Level Security evaluated and not adopted for v1 (`docs/adr/0013-row-level-security.md`); pip-audit and npm audit clean (`scripts/audit.sh`).
- **Browser smoke tests** committed in `frontend/e2e/` (Playwright, `scripts/e2e.sh`): dashboard and reports with CSV download, quotation to sales order, project board, assistant answer with sources, read-only viewer.
- **n8n verified in a real n8n 2.48.4** (`docs/N8N_VERIFICATION.md`): all six workflows end to end with Mailpit, signature, replay, duplicate and retry checks. Fixed on the way: workflow import failed on the shared tag (exports now have fixed ids), one webhook secret per workflow (`SMARTBIZ_WEBHOOK_SECRET_<NAME>`), n8n listen address, and inbound calls that reuse an `Idempotency-Key` with a different body now get 422 instead of the old answer.
- Permissions added: `projects.*`, `reports.export_data`, `procurement.view_reports`. API user throttle is configurable (`API_USER_THROTTLE`).

Deviations from the design docs:
- Quotations are their own model instead of a `kind` on sales orders (ADR 0014).
- Project managers with `projects.manage_project` see members-only projects too; the Employee role does not get `projects.view_all_time`.
- Export downloads use a signed link instead of the bearer token (ADR 0015). Reports live at `/api/v1/reports/<slug>/`.
- The load test uses a small httpx script instead of Locust or k6.

## Phase 6 — AI assistant and n8n automation (2026-12-04)
- **Outbound webhooks** (`apps.automation`): every domain event is written to the outbox in the same transaction as the change (AUT-01). A dispatcher (`SELECT … SKIP LOCKED`, every 10 s and right after commit) creates one delivery per matching subscription (unique per subscription + event) and sends it with `X-SmartBiz-Event`, `-Event-Id`, `-Timestamp` and `-Signature: v1=HMAC-SHA256(secret, "{ts}.{body}")`. Retries back off 30 s → 2 m → 10 m → 30 m → 1 h → 3 h → 6 h → 12 h with jitter; 400 or the 8th failure is `dead`, 410 also pauses the subscription. Dead deliveries can be retried from the UI.
- Subscriptions: https only outside development, event filter (`*` = all), secrets encrypted at rest (Fernet), shown once, rotatable with the old secret still valid for 24 h, "Send test" button.
- **API keys and the inbound n8n API** (`apps.integrations`): `Authorization: Api-Key sbz_live_<prefix>_<secret>` (SHA-256 hash stored), explicit permission codes that can never exceed the creator's, optional IP allow-list and expiry, revocation, 300 requests/min per key. POST actions also need `X-SmartBiz-Timestamp` + `X-SmartBiz-Signature` (key-specific signing secret, 5-minute window) and an `Idempotency-Key`; a retry replays the stored answer (`Idempotent-Replayed: true`). Endpoints: daily summary, overdue invoices, low stock, employee onboarding details, workflow callbacks (audited as `actor_type=api_key`), create purchase request. Inbound calls are logged and visible in the UI.
- **Scheduled events:** `finance.invoice_overdue` once per invoice per reminder stage (1, 7 and 14 days overdue, hourly job, de-duplicated); `reports.daily_summary_ready` at 08:00 in each organization's own timezone.
- **Six n8n workflows** in `automation/n8n-workflows/` (low stock, order confirmation, payment reminders, onboarding, daily report, purchase request notifications), plus n8n in `docker-compose.yml`. Each verifies the signature, rejects stale timestamps, de-duplicates by `event_id`, and reports back through a signed callback. A test keeps the exports credential-free and in step with the event catalogue; the verify and sign code was run against the backend's signing module.
- **AI assistant** (`apps.ai_assistant`): conversations per user, eleven read-only tools (sales summary, top products and customers, inventory status, low stock, reorder recommendations, receivables, payables, profit and loss, sales forecast, purchase status). Tools are offered and re-checked against the asking user's permissions and only read the active organization. Up to 5 tool rounds, the last without tools. Answers list their sources; tool calls, tokens and usage are logged (AI-07). Daily token limits per organization and per user (429 `ai_quota_exceeded`). Adapters for OpenAI and Gemini (`AI_PROVIDER`, `AI_MODEL`, `AI_API_KEY`), a fake adapter for tests, and a local keyword router used in development when no key is set.
- **Forecasting** (AI-06): deterministic weekly forecast in Python (Holt's linear trend with a small parameter search, moving average for short histories, "not enough history" under 4 weeks), with MAE/MAPE and a range; reorder advice from average demand over lead time plus safety days, minus stock and open purchase orders. The model only explains these numbers.
- Frontend: Automation (webhooks with one-time secret, test, pause, rotate; deliveries with retry; events with payloads; API keys with one-time key and signing secret; inbound calls) and the AI Assistant (conversation list, suggested questions, answers with sources and the reports looked up, usage card for `ai.view_usage`).
- Roles: Admin gets automation and AI administration; most business roles get `ai.use_assistant`; Viewer gets neither.

Deviations from the design docs:
- No streaming (SSE) of assistant answers; each answer arrives whole.
- Without an API key the assistant uses the local keyword router (it calls the same tools and repeats their figures, but its wording is basic). No real OpenAI or Gemini call has been made from this environment.
- Workflow callbacks are logged in the audit log but don't create a CRM activity yet.
- Event types and API-key permission codes are PostgreSQL array columns instead of join tables.
- The n8n workflows were checked by tests and by running their verify and sign code, but not inside a running n8n (no Docker here). The end-to-end run used a local receiver in place of n8n.
- `reports.view_daily_summary` is registered by `apps.integrations` because the reports app arrives in Phase 7.

## Phase 5 — Finance completion, HR and payroll (2026-12-04)
- **Financial statements** (FIN-07): profit and loss for any date range (revenue, cost of sales from `cogs` accounts, gross profit, operating expenses, net profit; defaults to the fiscal year so far) and balance sheet as of a date. Profit not yet closed to retained earnings shows in equity as "this fiscal year" and "earlier years", so the sheet always balances.
- **AR and AP aging**: open posted invoices and bills in buckets (not due, 1–30, 31–60, 61–90, over 90 days past due) by customer or supplier, with document lists. New permissions `finance.view_receivables` and `finance.view_payables` (given to Sales Manager and Purchasing Officer).
- **HR** (`apps.hr`, HR-01–07): departments (with head), designations, employees (`EMP-00001`, optional link to a member's login, manager, employment type, status). Creating an employee emits `hr.employee_onboarded`; offboarding cancels future leave and emits `hr.employee_offboarded`.
- **Leave:** leave types (yearly allowance, 0 = no limit; paid or unpaid), balances (allowed, taken, pending, available), requests with half-day steps, overlap and balance checks. The employee's manager or `hr.approve_leave` decides; nobody approves their own leave; rejecting needs a reason. Employees can cancel pending leave, and approved leave before it starts.
- **Payroll:** salary components (earning or deduction, fixed or % of basic, deductions owed to a chosen liability account), dated salary structures per employee. A run covers one month or part of one, can't overlap another run, and goes draft → computed → approved → posted (HR-05). Pay is prorated for joiners and leavers and reduced by approved unpaid leave. Posting creates one PAY journal entry: Dr Salaries expense (gross) / Cr Salaries payable (net) / Cr each deduction's liability. "Pay salaries" then posts Dr Salaries payable / Cr the bank. Posted runs and their payslips are locked by database triggers as well as by the code.
- **Salary privacy** (HR-07): salary structures, runs and payslips need `hr.view_salary`; the employee list never includes salary. Employees see only their own payslips from posted runs.
- **Self-service ("My HR")** for every member with an employee profile: profile, leave balance, apply for and cancel leave, own payslips, and requests from direct reports to approve.
- **Purchase requests** (needed by the n8n low-stock flow and B7.6): requesters create and submit, approvers (`procurement.approve_purchase_request`) approve or reject with a reason, and approved requests from several people become one draft purchase order. Submitting emits `procurement.purchase_request_submitted` with the approvers' names and emails; deciding emits `…_decided`.
- Frontend: Finance (Profit & loss, Balance sheet, Receivables aging, Payables aging), HR & Payroll (My HR, Employees with detail, Departments and designations, Leave requests, Leave types, Payroll runs with step-by-step actions and payslip breakdown, Salary components), Procurement → Purchase requests. Tabs follow permissions; "My HR" is visible to every member.
- Demo data: `seed_demo_hr` (see README).

Deviations from the design docs:
- Aging is computed in the sales and procurement apps and served under `/finance/reports/…-aging/`, because finance sits below them in the import layers. It uses current open amounts for documents dated on or before the chosen date.
- The overdue-invoice job lives in `apps.sales` but keeps its event name `finance.invoice_overdue`.
- Leave years are calendar years; leave days default to calendar days (no holiday or weekend calendar yet). Attendance (HR-08, a "could have") is not built.
- A payroll run covers at most one calendar month. Fixed deductions aren't prorated. Paying salaries is a separate step recorded on the posted run (`paid_at`), not a fifth status.
- Purchase requests have no department link yet, and numbers are assigned when the draft is created (a deleted draft leaves a gap).
- Departments and designations can be read with `hr.view_employee` (no separate permission).

## Phase 4 — Sales and Procurement (2026-12-04)
- **Procurement** (`apps.procurement`): suppliers (`SUP-00001`), purchase orders (draft → confirmed → closed/cancelled), goods receipts, supplier bills, supplier payments.
  - Receipts can be partial; each posts Dr Inventory / Cr GRNI at the PO cost and updates the weighted average. Receiving more than is open is refused (409 `receipt_exceeds_order`).
  - Bills follow three-way match: stock lines are billed against receipt lines, never more than received and not yet billed (409 `bill_exceeds_receipt`). Posting clears GRNI by the exact receipt value (the last bill takes the remainder, so GRNI ends at 0.00), adds input tax, credits AP. Expense lines (services) post straight to their expense account. A second posted bill with the same supplier invoice number is refused.
  - Supplier payments: Dr AP / Cr the payment method's account, allocated to bills.
- **Sales** (`apps.sales`): sales orders, deliveries, customer invoices, customer payments, sales returns, credit notes.
  - Deliveries can be partial; each issues stock at the current average cost and posts Dr COGS / Cr Inventory for exactly that delivery.
  - Invoices post AR, revenue (sales vs service revenue) and output tax only, never stock or COGS. "Create invoice" on an order drafts everything invoiceable now.
  - Returns bring goods back at their original delivery cost (Dr Inventory / Cr COGS), not today's average. Credit notes reverse revenue and tax; for stock lines only after the goods are returned, and only up to the invoice's open balance (refunds come later).
  - Customer payments: Dr method account / Cr AR, allocated to invoices.
- **Duplicate protection, in layers:** every posting locks the document and its lines (`SELECT … FOR UPDATE`, fixed order); a posted document can't be posted again (409 `already_posted`); the ledger allows one active entry per source document; stock movements are unique per source line. On top, all stock and money POSTs accept an `Idempotency-Key` header (`apps.idempotency`): a retry replays the stored answer (`Idempotent-Replayed: true`), the same key with a different body is 422, a request still running is 409; keys expire after 24 h; a failed request frees its key.
- **Pending decisions D11 and D12** are isolated in `apps/core/decisions.py` and blocked with 409 `decision_pending` (details in the README). The UI explains the block instead of showing a failure, and the dashboard lists both decisions.
- **Reconciliation:** new subledger check (Finance → Subledger check) compares AR with open invoices, AP with open bills and GRNI with received-not-billed value; the inventory check now shows receipts, deliveries and returns posted by their documents.
- Roles: Accountant gets invoices, bills and payments; Sales Rep creates orders only; Inventory Manager receives goods, delivers and handles returns; Purchasing Officer runs procurement; Sales Manager runs sales.
- All 39 new endpoints are in the tenant isolation harness.
- Frontend: Sales (orders with line editor, order detail with deliver / invoice / return actions, invoices, credit notes, payments with exact-cent allocation, deliveries and returns) and Procurement (suppliers, purchase orders, receive dialog, bills with price-difference warning, supplier payments). Posting buttons send an Idempotency-Key.
- Demo data: `seed_demo_documents`.
- Tests: 397 backend (92% coverage) including concurrent receipts, deliveries, payments and invoice posting (threads, exactly one wins), idempotent replay and key reuse, D11/D12 blocks, and full flows that end with AR, AP, GRNI, inventory and the trial balance all reconciled; 31 frontend. Playwright run of 18 steps through the UI with screenshots in `../screenshots/p4-*.png`.

Deviations from the design docs:
- Payments live in each module (`sales.CustomerPayment`, `procurement.SupplierPayment`) instead of one `finance_payment` table, so finance doesn't depend on sales or procurement.
- Quotations and purchase requests are not built yet; orders start as drafts.
- Payments must be fully allocated to open documents (no unallocated advances in v1).

## Phase 3 — Finance core, Inventory, CRM (2026-12-03)
- **Ledger** (`apps.finance`): chart of accounts seeded per org (20 generic accounts), journals, fiscal years with 12 monthly periods (from the org's start month), tax rates, payment methods, posting config (role → account, so code never hard-codes account numbers).
- Posting service: balanced entries only, open period only, gapless numbers per journal (`GEN-2026-00001`), one active entry per source document (409 `already_posted`), reversal as a linked mirror entry. Drafts for manual entries.
- The database enforces it too: posted entries and lines are immutable (trigger), a deferred trigger rejects any unbalanced posted entry at commit, composite FKs keep lines in the same org as their account, a line is debit **or** credit.
- Base currency locks once anything is posted (via the `base_currency_changing` signal).
- **Inventory** (`apps.inventory`): products (stock/service/consumable), categories, units, warehouses, append-only stock movements (trigger), cached stock levels locked with `SELECT … FOR UPDATE`. Weighted average cost per product and warehouse; issuing the last unit takes the exact remaining value (no stray cents). Opening stock (Dr Inventory / Cr Opening Balance Equity), adjustments (against Inventory Adjustment), transfers (no ledger effect), generic revaluation building block for D11. Low-stock event via the outbox.
- `receive_stock` / `issue_stock` are the primitives Phase 4 documents will call; the document posts its own entry (COGS at delivery, GRNI at receipt) and links it to the movements.
- Reports: stock valuation as of a date, inventory reconciliation (Inventory account vs stock ledger, listing unposted movements and manual postings), trial balance, account ledger with running balance.
- **CRM** (`apps.crm`): customers (auto codes `CUST-00001`), contacts (one primary), leads with a status machine and conversion (customer + contact + opportunity), opportunity pipeline with won/lost, activities on any record. Record scope: without `crm.view_all_records` users see only their own leads, opportunities and activities (Sales Rep role).
- Every new endpoint is in the tenant isolation harness (124 route checks).
- Frontend: Inventory (products, product detail with stock ledger, opening/adjust/transfer dialogs, stock levels, movements, warehouses, categories, valuation), Finance (chart of accounts, account ledger, journal with a balancing entry editor, entry detail with post/reverse, trial balance, inventory check, periods, tax rates, payment methods), CRM (customers, customer 360, leads with convert, pipeline board, activities). Tabs and routes follow permissions.
- Demo data command `seed_demo_data` (in a small `apps.demo` app at the top import layer).
- Tests: 296 backend (90% coverage), including a 4-thread race for the last unit (exactly one succeeds) and a 120-step random sequence checking stock and ledger invariants; 24 frontend. Playwright run through the UI with screenshots in `../screenshots/p3-*.png`.

Deviation from the schema doc: `StockLevel.stock_value` stores the exact running value (2 dp) alongside `average_cost`, so the stock report and the Inventory account can never drift by rounding.

## Phase 2 — Authentication & Administration (2026-12-03)
- JWT login, rotating refresh token in an HttpOnly cookie (path `/api/v1/auth/`, `X-Requested-With` required), logout with blacklist.
- Registration creates user + organization (owner) with currency/locale/timezone/fiscal year proposed from the browser, never hard-coded.
- Password reset (single-use, time-limited, no user enumeration) and change; both sign out every other session.
- Rate limits: login 5/min per IP and per email, register and reset 5/min per IP.
- RBAC: code-defined permission registry, `sync_permissions` (also after `migrate`), 10 default roles defined by patterns so later modules' permissions flow in automatically. Effective permissions cached per org version.
- Tenant context from `X-Organization-ID`, active membership check (404 otherwise), `HasOrgPermission` fails closed.
- Invitations: hashed tokens, 7-day expiry, single use, new-user and existing-user acceptance.
- Audit log app, written explicitly by services, append-only enforced by a PostgreSQL trigger.
- Admin UI: organization settings, members (roles, deactivate/reactivate, invite), roles editor, audit log viewer; org switcher; profile.
- Cross-tenant isolation harness: every tenant URL must be registered, and is tested for 404 with a foreign org header, 404 for foreign object IDs, and lists without foreign rows.
- Tests: 146 backend (93% coverage), 15 frontend.

Deviation from the docs: `audit` sits *below* `organizations` in the import layers (organizations' services write audit rows); the audit table still references the organization table by FK.

## Phase 1 — Foundation (2026-12-03)
- Django 5.2 project with split settings, django-environ, DRF, drf-spectacular, Celery + Redis, JSON logging with request ids, health endpoints.
- Custom email-login User (Argon2) created before the first migration; Organization, Membership, NumberSequence; TenantModel and tenant helpers.
- UUIDv7 primary keys from an in-house helper (Python 3.13 has no stdlib uuid7).
- Money helpers (Decimal only, ROUND_HALF_UP, allocation without lost cents).
- React 19 + TypeScript + Vite + Tailwind shell, apiClient with in-memory access token.
- Tests: number-sequence concurrency (8 threads, 80 numbers, no duplicates or gaps), money rounding, error envelope, tenant scoping.
- Not done here: CI workflow (GitHub excluded for now), Docker run (no Docker daemon in the build environment).

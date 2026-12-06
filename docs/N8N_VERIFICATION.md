# n8n verification (2026-12-04)

The six workflows in `automation/n8n-workflows/` were run in a **real n8n 2.48.4**
(Docker image `n8nio/n8n:2.48.4`) against the SmartBiz development server, a Celery worker
and beat, and Mailpit `v1.33.0` as the mail server. Nothing below used a mock receiver.

## Setup used

- SmartBiz side, through the REST API as the Indus Traders owner: one API key
  (`automation.write_callbacks`, `reports.view_daily_summary`, `hr.view_employee`,
  `procurement.create_purchase_request`) and six webhook subscriptions, one per workflow,
  each with its own secret.
- n8n side: `n8n import:credentials` (an SMTP credential for Mailpit),
  `n8n import:workflow --separate`, `n8n publish:workflow` for each, then `n8n start` with the
  SmartBiz variables in its environment.

## Results

| Check | How | Result |
|---|---|---|
| Low stock (01) | Stock adjustment through the API took MN-24 below its reorder level | Delivered, email "Low stock: MN-24" sent, signed callback accepted |
| Order confirmation (02) | Sales order created and confirmed through the API | Delivered and verified; no email because that customer has no email address (workflow stops by design, so no callback) |
| Payment reminders (03) | Hourly overdue job run once | 8 events delivered, 5 reminder emails (customers with email), 5 callbacks |
| Onboarding (04) | Employee created through the API | Workflow fetched onboarding details with the API key, welcome email sent, callback accepted |
| Daily report (05) | Daily-summary job run for 08:00 Asia/Karachi | Workflow fetched the summary with the API key, report emailed, callback accepted |
| Purchase requests (06) | Request created, submitted, approved | "needs approval" and "was approved" emails, two callbacks |
| All deliveries | SmartBiz delivery log | 14 of 14 succeeded |
| Body changed after signing | Raw POST to the n8n webhook | Execution failed at "Bad SmartBiz signature", nothing sent |
| Timestamp 10 minutes old | Valid signature, old timestamp | Failed at "Stale or missing timestamp" |
| Another workflow's secret | Signed with the order-confirmation secret | Rejected as a bad signature |
| Exact duplicate of a delivered event | Same body, fresh valid signature | Execution succeeded but dropped the known `event_id`: no second email or callback |
| Retry after an outage | n8n stopped, employee created, n8n started | Attempt 1 "connection refused", status `retrying`; attempt 2 about 30 s later succeeded; one welcome email |
| Callback idempotency | Same signed callback twice | Second answer replayed with `Idempotent-Replayed: true`; one audit entry |
| Callback key reused with a different body | Same Idempotency-Key, different status | **Found a gap:** it was replayed. Fixed: now 422 `idempotency_key_reused`, with a test |
| Callback with a bad signature, old timestamp, no API key, unknown event | Direct POSTs | 401, 401, 401, 400 |

## Problems found and fixed during the run

1. **Importing the six exports failed** in n8n 2.x (`UNIQUE constraint failed:
   tag_entity.name`): every file declared the "SmartBiz" tag without an id. The exports now
   carry fixed workflow ids (`smartbizWf000001`…) and a fixed tag id, so a second import
   updates the workflows instead of failing or duplicating them.
2. **One shared webhook secret was not possible**: SmartBiz generates a secret per
   subscription, but every workflow read a single `SMARTBIZ_WEBHOOK_SECRET`. Each workflow
   now reads its own variable (`SMARTBIZ_WEBHOOK_SECRET_LOW_STOCK` and so on) and falls back
   to the shared one.
3. **n8n 2.x listens on `::` by default** and refused to start without IPv6. Compose now sets
   `N8N_LISTEN_ADDRESS=0.0.0.0`. The image is pinned to 2.48.4 instead of `latest`.
4. The inbound idempotency gap in the table above.

## Not verified here

- The email node with a real mail provider (only Mailpit).
- The optional "create purchase request" branch of workflow 01 is disabled in the export
  and was not run; the endpoint itself is covered by API tests.
- n8n inside `docker compose` networking: the run used host networking, with the same
  images and settings.

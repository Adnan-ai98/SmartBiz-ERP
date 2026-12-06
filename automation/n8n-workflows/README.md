# SmartBiz n8n workflows

Six workflow exports for the self-hosted n8n in `docker compose` (decision D9). They contain
no credentials: secrets come from environment variables, and the email nodes use an SMTP
credential you create in n8n (Mailpit at `mailpit:1025` locally).

| File | Trigger event | What it does |
|------|---------------|--------------|
| `01-low-stock-notification.json` | `inventory.stock_low` | Emails the inventory manager. A disabled branch proposes a purchase request through `/integrations/n8n/actions/create-purchase-request/` (people still approve it in SmartBiz). |
| `02-sales-order-confirmation.json` | `sales.order_confirmed` | Emails the customer their order summary. |
| `03-payment-reminders.json` | `finance.invoice_overdue` | One reminder per stage (1, 7, 14 days overdue), wording by stage. |
| `04-employee-onboarding.json` | `hr.employee_onboarded` | Fetches onboarding details, sends a welcome email with the manager in copy. |
| `05-daily-business-report.json` | `reports.daily_summary_ready` | Fetches the daily summary (08:00 organization time) and emails it. |
| `06-purchase-request-notification.json` | `procurement.purchase_request_submitted` / `_decided` | Emails approvers, then the requester once decided. |

Every workflow:

1. Starts with a Webhook trigger (raw body on).
2. **Verifies** `X-SmartBiz-Signature` (HMAC-SHA256 over `"{timestamp}.{raw body}"`), rejects
   timestamps older than 5 minutes, and drops an `event_id` it has already handled.
3. Does its job, then **reports back** with a signed `POST /integrations/n8n/callbacks/`
   (API key + HMAC + `Idempotency-Key: callback-<event_id>`), which shows in the audit log.

## Set up locally

Tested with n8n **2.48.4** (the version pinned in `docker-compose.yml`), see
`docs/N8N_VERIFICATION.md`.

1. In SmartBiz, **Automation → API keys → New API key** with `automation.write_callbacks`,
   `reports.view_daily_summary`, `hr.view_employee` (and `procurement.create_purchase_request`
   for the reorder branch). Put the key and its signing secret in `.env` as
   `SMARTBIZ_API_KEY` and `SMARTBIZ_SIGNING_SECRET`.
2. **Automation → Webhooks → New webhook**, once per workflow, with the URL
   `http://n8n:5678/webhook/<path>` and the event type(s) from the table below. Each
   subscription shows its own signing secret once; put it in `.env` under that workflow's
   variable.

   | Workflow | Webhook path | Secret variable |
   |---|---|---|
   | 01 low stock | `smartbiz-low-stock` | `SMARTBIZ_WEBHOOK_SECRET_LOW_STOCK` |
   | 02 order confirmation | `smartbiz-order-confirmed` | `SMARTBIZ_WEBHOOK_SECRET_ORDER_CONFIRMED` |
   | 03 payment reminders | `smartbiz-invoice-overdue` | `SMARTBIZ_WEBHOOK_SECRET_INVOICE_OVERDUE` |
   | 04 onboarding | `smartbiz-employee-onboarded` | `SMARTBIZ_WEBHOOK_SECRET_EMPLOYEE_ONBOARDED` |
   | 05 daily report | `smartbiz-daily-summary` | `SMARTBIZ_WEBHOOK_SECRET_DAILY_SUMMARY` |
   | 06 purchase requests | `smartbiz-purchase-requests` | `SMARTBIZ_WEBHOOK_SECRET_PURCHASE_REQUESTS` |

   `SMARTBIZ_WEBHOOK_SECRET` is still read as a fallback when a per-workflow variable is empty.
   Also set `SMARTBIZ_MAIL_FROM`, `SMARTBIZ_INVENTORY_EMAIL` and `SMARTBIZ_REPORT_EMAILS`.
3. `docker compose up -d n8n mailpit`, then import and publish the workflows:

   ```bash
   docker compose exec n8n n8n import:workflow --separate --input=/workflows
   for i in 1 2 3 4 5 6; do docker compose exec n8n n8n publish:workflow --id=smartbizWf00000$i; done
   docker compose restart n8n
   ```

   The exports carry fixed workflow and tag ids, so importing again updates them instead of
   creating copies.
4. Open http://localhost:5678, create an **SMTP** credential (host `mailpit`, port `1025`, no
   SSL, no login) and select it in each workflow's email node. Sent mail shows in Mailpit at
   http://localhost:8025.
5. Cause an event (for example, adjust a product below its reorder level) and check
   **Automation → Deliveries** in SmartBiz, the n8n executions list, Mailpit, and the
   workflow callback in SmartBiz's audit log.

A workflow whose customer has no email address stops quietly after the signature check and
sends no callback.

`apps/automation/tests/test_n8n_workflows.py` checks these files stay valid and free of
credentials, and that each one listens for real catalogue events.

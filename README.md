# SmartBiz ERP

**A Multi-Tenant Enterprise Resource Planning System**

SmartBiz ERP is a full-stack, multi-tenant Enterprise Resource Planning (ERP) platform designed to help businesses manage their daily operations through a centralized system.

Built with **Django REST Framework, React, TypeScript, PostgreSQL, Redis, and Celery**, it brings together finance, inventory, sales, procurement, CRM, HR, payroll, automation, reporting, and AI-powered business assistance.

---

## Features

### Core ERP Modules

- **Dashboard:** Business KPIs, charts, and permission-based insights.
- **Finance & Accounting:** Double-entry accounting, journal entries, fiscal periods, tax management, trial balance, profit and loss, and balance sheet.
- **Inventory Management:** Products, warehouses, stock movements, weighted-average costing, stock transfers, adjustments, and valuation.
- **Sales Management:** Sales orders, partial deliveries, invoices, payments, returns, credit notes, and quotations.
- **Procurement:** Suppliers, purchase orders, partial receipts, supplier bills, three-way matching, and purchase requests.
- **CRM:** Customer management, contacts, leads, sales pipelines, and activity tracking.
- **Human Resources:** Departments, employees, leave management, approvals, and employee self-service.
- **Payroll:** Salary structures, components, proration, unpaid leave calculations, payroll approval, posting, and payment.
- **Project Management:** Projects, team members, Kanban task boards, and time tracking.
- **Reports:** Standard business reports, CSV exports, and background export processing.

### Automation & AI

- AI business assistant powered by Google Gemini.
- Permission-checked AI tools and offline fallback.
- Sales forecasting and inventory reorder recommendations.
- n8n integration with six workflow automations.
- Outbound webhooks with HMAC signing, retries, and dead-letter handling.
- Inbound API integration with HMAC verification and idempotency.
- Scheduled business events and background processing.

### Security & Architecture

- Multi-tenant organization architecture.
- Role-Based Access Control (RBAC).
- JWT authentication with HttpOnly refresh cookies.
- Organization-level data isolation.
- Append-only audit logs.
- API keys and secure webhook authentication.
- Security headers and Content Security Policy.
- Non-root production containers.
- Backup and restore scripts.

---

## Technology Stack

| Layer | Technologies |
|---|---|
| Backend | Python 3.13, Django, Django REST Framework |
| Frontend | React, TypeScript, Vite |
| Database | PostgreSQL 16 |
| Background Jobs | Celery, Redis |
| AI Integration | Google Gemini, google-genai |
| Workflow Automation | n8n |
| API Documentation | OpenAPI |
| Testing | Pytest, Vitest, Playwright |
| Code Quality | Ruff, Mypy, Oxlint, Prettier |
| Infrastructure | Docker, Docker Compose, Gunicorn, Nginx |

---

## Project Progress

All eight development phases have been completed locally.

| Phase | Scope | Status |
|---|---|---|
| 1 | Foundation, users, organizations, tenancy, and frontend shell | Completed |
| 2 | Authentication, RBAC, invitations, and audit logging | Completed |
| 3 | Finance, inventory, and CRM | Completed |
| 4 | Sales, procurement, deliveries, receipts, and reconciliation | Completed |
| 5 | Financial statements, HR, payroll, and purchase requests | Completed |
| 6 | Webhooks, API integrations, n8n, and AI assistant | Completed |
| 7 | Dashboard, reports, exports, quotations, projects, and hardening | Completed |
| 8 | Production images, Nginx, Gunicorn, backups, and documentation | Completed locally |

**Note:** Production-like deployment has been tested locally. Public hosting, domains, CI/CD deployment, and cloud infrastructure are outside the current milestone.

---

## Important Business Rules

The system implements several accounting and operational controls, including:

- Double-entry accounting with balanced journal postings.
- Idempotent financial posting to prevent duplicate transactions.
- Weighted-average inventory costing.
- Three-way matching between purchase orders, goods receipts, and supplier bills.
- Purchase price variance handling with configurable organization tolerance.
- Independent approval for purchase price variances exceeding the configured tolerance.
- Stock invoicing restricted to quantities delivered and not already invoiced.
- Tenant isolation across business organizations.

See the Architecture Decision Records in `docs/` for detailed business rules and implementation decisions.

---

## Demo Environment

The development seed command creates two sample organizations with realistic business data.

| Organization | Currency | Time Zone | Owner Account |
|---|---|---|---|
| Indus Traders | PKR | Asia/Karachi | `owner@indus.test` |
| Hudson Supply Co | USD | America/New_York | `owner@hudson.test` |

**Default development password:** `Demo-pass-2026`

The seed command also creates sample customers, products, stock, orders, invoices, procurement records, employees, payroll, quotations, projects, and other business data.

These credentials are for development and testing only. Never use demo credentials in production.

---

## Getting Started

### Requirements

- Docker Desktop with Docker Compose
- Git

For running without Docker:

- Python 3.13
- Node.js 22
- PostgreSQL 16
- Redis 7
- uv

### Run with Docker

Clone the repository:

```bash
git clone https://github.com/Adnan-ai98/SmartBiz-ERP.git
cd SmartBiz-ERP
```

Build and start the development environment:

```bash
docker compose up --build
```

Once the services are running, open:

| Service | URL |
|---|---|
| Frontend | http://localhost:5173 |
| Backend API | http://localhost:8000 |
| API Documentation | http://localhost:8000/api/v1/docs/ |
| Readiness Check | http://localhost:8000/health/ready/ |
| Django Admin | http://localhost:8000/admin/ |
| n8n | http://localhost:5678 |

### Demo Login

```text
Email: owner@indus.test
Password: Demo-pass-2026
```

For detailed installation, environment configuration, database setup, and troubleshooting, see the project documentation.

---

## AI Assistant Configuration

SmartBiz ERP integrates Google Gemini through Google's official `google-genai` SDK.

To enable Gemini:

1. Create an API key at [Google AI Studio](https://aistudio.google.com/apikey).
2. Add the following configuration to `backend/.env`:

```env
AI_PROVIDER=gemini
GEMINI_API_KEY=your-key
GEMINI_MODEL=gemini-3.8-flash
AI_TIMEOUT_SECONDS=30
AI_FALLBACK_TO_LOCAL=true
```

3. Restart the backend service.

The API key is accessed only by the backend and is never exposed to the frontend.

If Gemini is unavailable, the system can fall back to its permission-checked offline assistant.

---

## Quality Assurance

The project includes automated checks for backend and frontend quality.

Run the complete quality gate:

```bash
./scripts/check.sh
```

Additional verification scripts:

```bash
scripts/e2e.sh
scripts/audit.sh
python scripts/perf/loadtest.py
```

These cover:

- Python linting, formatting, and type checking.
- Backend tests and coverage.
- Database migration checks.
- OpenAPI schema validation.
- Frontend linting and formatting.
- TypeScript checks and frontend tests.
- Production frontend build.
- Playwright end-to-end smoke tests.
- Dependency security auditing.
- Performance and load testing.

---

## Project Structure

```text
SmartBiz-ERP/
│
├── backend/
│   ├── config/
│   ├── apps/
│   │   ├── accounts/
│   │   ├── organizations/
│   │   ├── audit/
│   │   ├── finance/
│   │   ├── inventory/
│   │   ├── crm/
│   │   ├── sales/
│   │   ├── procurement/
│   │   ├── hr/
│   │   ├── automation/
│   │   ├── integrations/
│   │   ├── ai_assistant/
│   │   ├── projects/
│   │   ├── reports/
│   │   └── demo/
│   └── tests/
│
├── frontend/
│   └── src/
│       ├── lib/
│       ├── features/
│       └── pages/
│
├── automation/
│   └── n8n-workflows/
│
├── docker/
├── docs/
├── e2e/
├── scripts/
│
├── docker-compose.yml
├── docker-compose.prod.yml
└── README.md
```

---

## Documentation

Detailed technical documentation is maintained separately:

- `docs/` — Architecture, implementation decisions, and technical documentation.
- `docs/PERFORMANCE.md` — Performance and load testing.
- `docs/N8N_VERIFICATION.md` — n8n integration and verification.
- `docs/runbooks/RESTORE.md` — Backup and restore procedures.
- `automation/n8n-workflows/` — Exported workflow definitions.

---

## Project Status

**Development:** Completed locally — Phases 1–8.

**Production readiness:** Production-like stack and operational scripts have been tested locally. Public hosting and deployment remain separate tasks.

---

## License

No open-source license has been specified yet. All rights reserved unless a license is added to this repository.

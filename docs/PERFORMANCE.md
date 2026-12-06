# Performance review (Phase 7, NFR-07)

Target (NFR-07): p95 API latency under 300 ms for list and detail endpoints with up to
50k rows per tenant table, and under 1 s for dashboards.

## Dataset

`python manage.py seed_volume_data --owner-email owner@indus.test` creates a separate
organization in one transaction (about 15 s): 5,000 customers, 2,000 products, 50,000
stock movements with correct running balances, 20,000 sales orders and 20,000 posted
invoices, each with a balanced journal entry. The database also holds the demo
organizations, so the tenant filter is exercised (other tenants' rows are present).

## Method

`scripts/perf/loadtest.py` (httpx, threads). The API ran under Gunicorn with 4 sync
workers, `DJANGO_DEBUG=false`, PostgreSQL 16 and Redis on the same 4-CPU container, and
the per-user throttle raised (`API_USER_THROTTLE=100000/min`) so the test measures the
app rather than the rate limiter. 8 client threads, 20 rounds over 36 endpoints (720
requests): 11 lists (including search, a deep page and ordering), 15 detail views and
10 dashboard and report endpoints.

```
API_USER_THROTTLE=100000/min DJANGO_DEBUG=false .venv/bin/gunicorn config.wsgi -w 4 -b 127.0.0.1:8001
LOADTEST_TOKEN=<access token> .venv/bin/python ../scripts/perf/loadtest.py --org <org id> --rounds 20
```

## Results (2026-12-04, after the fixes below)

| Endpoint | p50 ms | p95 ms | Target ms |
|---|---:|---:|---:|
| sales/invoices/ | 98 | 126 | 300 |
| sales/orders/ | 99 | 126 | 300 |
| sales/quotations/ | 100 | 112 | 300 |
| crm/customers/ (and search) | 46–53 | 69–72 | 300 |
| inventory/products/ (and search) | 40–44 | 53–64 | 300 |
| inventory/movements/ | 114 | 149 | 300 |
| inventory/stock-levels/ | 40 | 51 | 300 |
| finance/journal-entries/ | 54 | 60 | 300 |
| sales/invoices/ page 50 | 48 | 72 | 300 |
| detail views (15) | 21–51 | 26–63 | 300 |
| dashboard KPIs | 143 | 279 | 1000 |
| dashboard charts (4) | 22–119 | 29–240 | 1000 |
| reports (sales by product/customer, inventory valuation, AR aging, trial balance) | 34–150 | 66–274 | 1000 |

720 requests in 5.4 s (134 req/s), overall p95 144 ms, median 42 ms. **All 36
endpoints meet the target.**

## What the review found and changed

1. **Sales order and invoice lists sorted 20,000 rows per page.** `EXPLAIN ANALYZE`
   showed a sequential scan plus hash joins on every row, then a top-N sort (66 ms for
   invoices, 26 ms for orders, single user). Added indexes matching the default list
   ordering, `(organization, -invoice_date, -created_at)` and
   `(organization, -order_date, -created_at)`, plus `(organization, status, due_date)`
   for open-invoice lookups (migration `sales.0003_list_indexes`). The same queries now
   use an index range scan and take 0.7 ms and 0.3 ms. Under load, p95 for the order
   list went from 339 ms (over target) to 126 ms.
2. **Aging built model instances for every open invoice.** AR and AP aging (used by
   the dashboard KPIs, the receivables chart and two reports) loaded full
   `CustomerInvoice`/`SupplierBill` objects with their customer. They now read only the
   needed columns with `values_list(...).iterator()`. AR aging went from about 400 ms
   to 130 ms single-user; dashboard KPIs p95 from 653 ms to 279 ms.
3. **N+1 queries.** `tests/test_query_counts.py` calls every list endpoint with 1 and
   with 6 rows and fails if the query count grows. It found five lists that counted
   related rows per row (roles, webhooks, events, departments, payroll runs); they now
   use annotations.

Earlier phases already had indexes for the main lookups (tenant + number, tenant +
status, stock movements by product and date). Queries not reached by the load test,
such as rarely used admin lists, were not individually reviewed.

## Limits of this test

- One machine runs the client, Gunicorn, PostgreSQL and Redis, so numbers are for
  comparison, not a capacity plan.
- Read traffic only. Posting (invoices, deliveries, payroll) is covered by the
  concurrency tests in the test suite, not by this load test.
- The test was written with httpx instead of Locust or k6 to avoid a new dependency;
  it reports the same p50/p95 figures.

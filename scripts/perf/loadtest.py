"""
Load test for NFR-07: p95 latency of list/detail endpoints (< 300 ms) and
dashboards/reports (< 1 s) on a tenant with tens of thousands of rows.

    # 1. make a big organization (development database only)
    python manage.py seed_volume_data --owner-email owner@indus.test
    # 2. serve the API like production (gunicorn, DEBUG off, throttle raised)
    API_USER_THROTTLE=100000/min DJANGO_DEBUG=false gunicorn config.wsgi -w 4 -b 127.0.0.1:8001
    # 3. run
    LOADTEST_TOKEN=<access token> python ../scripts/perf/loadtest.py \
        --base http://127.0.0.1:8001 --org <organization id>

The token can come from the login endpoint or, on a dev box, from
`manage.py shell -c "from apps.accounts.tokens import issue_tokens; ..."`.
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

LIST = [
    "sales/invoices/",
    "sales/orders/",
    "sales/quotations/",
    "crm/customers/",
    "crm/customers/?search=Customer%2004",
    "inventory/products/",
    "inventory/products/?search=P0019",
    "inventory/movements/",
    "inventory/stock-levels/",
    "finance/journal-entries/",
    "sales/invoices/?ordering=-invoice_date&page=50",
]
DASH = [
    "reports/dashboard/kpis/",
    "reports/dashboard/charts/sales-trend/",
    "reports/dashboard/charts/top-products/",
    "reports/dashboard/charts/receivables-aging/",
    "reports/dashboard/charts/expenses-by-category/",
    "reports/sales-by-product/",
    "reports/sales-by-customer/",
    "reports/inventory-valuation/",
    "reports/ar-aging/",
    "reports/trial-balance/",
]


def pct(values: list[float], p: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8001")
    ap.add_argument("--org", required=True)
    ap.add_argument("--rounds", type=int, default=20)
    ap.add_argument("--threads", type=int, default=8)
    a = ap.parse_args()
    token = os.environ["LOADTEST_TOKEN"]
    headers = {"Authorization": f"Bearer {token}", "X-Organization-ID": a.org}
    client = httpx.Client(base_url=f"{a.base}/api/v1/", headers=headers, timeout=30)

    # Detail endpoints: take ids from the first page of each list.
    detail = []
    for path in ("sales/invoices/", "sales/orders/", "crm/customers/", "inventory/products/",
                 "finance/journal-entries/"):
        r = client.get(path)
        r.raise_for_status()
        detail += [f"{path}{row['id']}/" for row in r.json()["results"][:3]]

    targets = [(p, 0.300) for p in LIST + detail] + [(p, 1.0) for p in DASH]
    for path, _ in targets:  # warm up and fail fast on a broken endpoint
        r = client.get(path)
        if r.status_code != 200:
            print(f"{path}: HTTP {r.status_code} {r.text[:200]}")
            return 1

    timings: dict[str, list[float]] = {p: [] for p, _ in targets}

    def hit(path: str) -> None:
        t = time.perf_counter()
        r = client.get(path)
        timings[path].append(time.perf_counter() - t)
        if r.status_code != 200:
            raise RuntimeError(f"{path}: HTTP {r.status_code}")

    jobs = [p for _ in range(a.rounds) for p, _ in targets]
    started = time.perf_counter()
    with ThreadPoolExecutor(a.threads) as pool:
        list(pool.map(hit, jobs))
    wall = time.perf_counter() - started

    failed = 0
    print(f"{'endpoint':58} {'p50 ms':>8} {'p95 ms':>8} {'target':>7}")
    for path, limit in targets:
        v = timings[path]
        p50, p95 = pct(v, 50) * 1000, pct(v, 95) * 1000
        ok = p95 <= limit * 1000
        failed += not ok
        print(f"{path[:58]:58} {p50:8.0f} {p95:8.0f} {limit * 1000:7.0f} {'ok' if ok else 'SLOW'}")
    allv = [x for v in timings.values() for x in v]
    print(f"\n{len(allv)} requests, {a.threads} threads, {wall:.1f}s, "
          f"{len(allv) / wall:.0f} req/s, overall p95 {pct(allv, 95) * 1000:.0f} ms, "
          f"median {statistics.median(allv) * 1000:.0f} ms")
    print("PASS" if not failed else f"FAIL: {failed} endpoint(s) over target")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

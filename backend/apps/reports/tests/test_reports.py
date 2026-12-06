"""Dashboard (DSH-01..04), standard reports (RPT-01..03), exports (RPT-05, ADM-11)."""

from __future__ import annotations

import csv
import datetime as dt
import io
import zipfile
from decimal import Decimal

import pytest
from django.core import signing
from django.test import override_settings

from apps.crm.models import Customer
from apps.organizations.services import local_today
from apps.procurement.models import Supplier
from apps.reports import services
from apps.reports.models import ExportStatus, ReportExport
from apps.reports.registry import REPORTS
from tests.factories import OrganizationFactory
from tests.flows import expense_bill, opening_stock, service_invoice
from tests.isolation import make_product

D = Decimal
pytestmark = pytest.mark.django_db
BASE = "/api/v1/reports"


@pytest.fixture
def org():
    return OrganizationFactory()


@pytest.fixture
def owner(org, make_member):
    return make_member(org, owner=True)


@pytest.fixture
def client(org, owner, auth_client):
    return auth_client(owner, org)


@pytest.fixture
def data(org, owner):
    today = local_today(org)
    cust = Customer.objects.create(organization=org, name="=cmd|' /C calc'!A0", code="C-1")
    service_invoice(org, owner, cust, "1000", invoice_date=today, due_date=today)
    service_invoice(
        org,
        owner,
        cust,
        "500",
        invoice_date=today - dt.timedelta(days=40),
        due_date=today - dt.timedelta(days=35),
    )
    sup = Supplier.objects.create(organization=org, name="Landlord", code="S-1")
    expense_bill(org, owner, sup, "300", bill_date=today, due_date=today)
    widget = make_product(org, sku="W-1", name="Widget", reorder_level=5)
    opening_stock(org, widget, "3", "10")
    return {"today": today}


def test_dashboard_kpis_for_owner(client, data):
    r = client.get(f"{BASE}/dashboard/kpis/")
    assert r.status_code == 200
    k = r.data["kpis"]
    assert set(k) == {
        "revenue",
        "receivables",
        "payables",
        "low_stock",
        "open_sales_orders",
        "open_purchase_orders",
    }
    assert k["revenue"]["value"] == D("1000.00")
    assert k["receivables"]["value"] == D("1500.00") and k["receivables"]["overdue"] == D("500.00")
    assert k["payables"]["value"] == D("300.00")
    assert k["low_stock"]["value"] == 1


def test_widgets_follow_permissions(org, make_member, auth_client, data):
    rep = auth_client(make_member(org, roles=["Sales Rep"]), org)
    k = rep.get(f"{BASE}/dashboard/kpis/").data["kpis"]
    assert "payables" not in k and "receivables" not in k
    assert "open_sales_orders" in k
    assert rep.get(f"{BASE}/dashboard/charts/expenses-by-category/").status_code == 403
    emp = auth_client(make_member(org, roles=["Employee"]), org)
    assert emp.get(f"{BASE}/dashboard/kpis/").data["kpis"] == {}


def test_charts(client, data):
    today = data["today"]
    year_ago = today - dt.timedelta(days=200)
    r = client.get(
        f"{BASE}/dashboard/charts/sales-trend/", {"from": str(year_ago), "to": str(today)}
    )
    assert r.status_code == 200 and r.data["grain"] == "month"
    assert sum(p["revenue"] for p in r.data["points"]) == D("1500.00")
    r = client.get(f"{BASE}/dashboard/charts/receivables-aging/")
    buckets = {b["bucket"]: b["amount"] for b in r.data["buckets"]}
    assert buckets["current"] == D("1000.00") and buckets["31_60"] == D("500.00")
    r = client.get(f"{BASE}/dashboard/charts/expenses-by-category/")
    assert r.data["categories"][0]["amount"] == D("300.00")
    r = client.get(f"{BASE}/dashboard/charts/top-products/", {"from": str(year_ago)})
    assert len(r.data["products"]) == 2


def test_date_range_validation(client):
    r = client.get(f"{BASE}/dashboard/kpis/", {"from": "2026-05-01", "to": "2026-04-01"})
    assert r.status_code == 400
    assert client.get(f"{BASE}/dashboard/kpis/", {"from": "May"}).status_code == 400
    r = client.get(f"{BASE}/sales-by-period/", {"grain": "year"})
    assert r.status_code == 400


def test_every_report_runs_for_an_owner(client, data):
    for r in REPORTS.values():
        resp = client.get(f"{BASE}/{r.slug}/", {"from": str(data["today"] - dt.timedelta(days=60))})
        assert resp.status_code == 200, (r.key, resp.data)
        assert resp.data["columns"] and isinstance(resp.data["rows"], list)


def test_report_figures(client, data):
    r = client.get(
        f"{BASE}/sales-by-customer/", {"from": str(data["today"] - dt.timedelta(days=60))}
    )
    assert r.data["rows"][0]["revenue"] == D("1500.00")
    r = client.get(f"{BASE}/purchases-by-supplier/")
    assert r.data["rows"][0]["supplier"] == "Landlord" and r.data["rows"][0]["open"] == D("300.00")
    r = client.get(f"{BASE}/inventory-valuation/")
    assert r.data["totals"]["value"] == D("30.00")
    r = client.get(f"{BASE}/trial-balance/")
    assert r.data["meta"]["balanced"] is True
    r = client.get(f"{BASE}/stock-ledger/", {"from": str(data["today"] - dt.timedelta(days=365))})
    assert r.data["rows"][0]["sku"] == "W-1"


def test_catalog_and_report_permissions(org, make_member, auth_client):
    rep = auth_client(make_member(org, roles=["Sales Rep"]), org)
    keys = {r["key"] for r in rep.get(f"{BASE}/").data["reports"]}
    assert "sales_by_product" in keys and "payroll_summary" not in keys
    assert rep.get(f"{BASE}/payroll-summary/").status_code == 403
    assert rep.get(f"{BASE}/balance-sheet/").status_code == 403
    hr = auth_client(make_member(org, roles=["HR Manager"]), org)
    assert hr.get(f"{BASE}/payroll-summary/").status_code == 200


def test_csv_download_escapes_formulas(client, data):
    r = client.get(
        f"{BASE}/sales-by-customer/",
        {"export": "csv", "from": str(data["today"] - dt.timedelta(days=60))},
    )
    assert r.status_code == 200 and r["Content-Type"] == "text/csv"
    assert 'filename="sales-by-customer-' in r["Content-Disposition"]
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert rows[0] == ["Customer", "Invoices", "Revenue (net)"]
    assert rows[1][0].startswith("'=")  # spreadsheets won't run it
    assert rows[-1][0] == "Total" and rows[-1][2] == "1500.00"


def test_background_export_and_signed_download(
    org, client, data, settings, tmp_path, django_capture_on_commit_callbacks
):
    settings.MEDIA_ROOT = tmp_path
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(f"{BASE}/exports/", {"report_key": "ar_aging", "params": {}}, format="json")
    assert r.status_code == 202, r.data
    export = client.get(f"{BASE}/exports/{r.data['id']}/").data
    assert export["status"] == "done" and export["row_count"] == 1
    url = export["download_url"]
    assert url and "/exports/download/" in url
    from rest_framework.test import APIClient

    anon = APIClient()  # the link itself is the credential
    resp = anon.get(url)
    assert resp.status_code == 200
    body = b"".join(resp.streaming_content).decode("utf-8-sig")
    assert body.startswith("Customer,")
    # Tampered or expired links don't work.
    assert anon.get(url.replace("/download/", "/download/x")).status_code == 404
    with override_settings(REPORT_EXPORT_LINK_MAX_AGE=-1):
        assert anon.get(url).status_code == 404


def test_exports_are_private_to_the_requester(
    org, client, make_member, auth_client, data, tmp_path, settings
):
    settings.MEDIA_ROOT = tmp_path
    r = client.post(f"{BASE}/exports/", {"report_key": "sales_by_product"}, format="json")
    accountant = auth_client(make_member(org, roles=["Accountant"]), org)
    assert accountant.get(f"{BASE}/exports/{r.data['id']}/").status_code == 404
    assert accountant.get(f"{BASE}/exports/").data["count"] == 0


def test_export_permissions(org, make_member, auth_client):
    rep = auth_client(make_member(org, roles=["Sales Rep"]), org)
    # Sales reps can view sales reports but have no export permission.
    r = rep.post(f"{BASE}/exports/", {"report_key": "sales_by_product"}, format="json")
    assert r.status_code == 403
    acc = auth_client(make_member(org, roles=["Accountant"]), org)
    assert (
        acc.post(f"{BASE}/exports/", {"report_key": "payroll_summary"}, format="json").status_code
        == 403
    )
    assert acc.post(f"{BASE}/exports/", {"report_key": "nope"}, format="json").status_code == 400
    assert (
        acc.post(f"{BASE}/exports/", {"report_key": "organization_data"}, format="json").status_code
        == 403
    )


def test_owner_exports_all_organization_data_without_secrets(
    org, client, data, tmp_path, settings, django_capture_on_commit_callbacks
):
    settings.MEDIA_ROOT = tmp_path
    other = OrganizationFactory()
    Customer.objects.create(organization=other, name="Not mine", code="X-1")
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(f"{BASE}/exports/", {"report_key": "organization_data"}, format="json")
    assert r.status_code == 202
    export = ReportExport.objects.get(pk=r.data["id"])
    assert export.status == ExportStatus.DONE and export.format == "zip"
    with zipfile.ZipFile(export.file.open("rb")) as zf:
        names = set(zf.namelist())
        assert {"organization.csv", "manifest.csv", "README.txt", "crm/customer.csv"} <= names
        customers = zf.read("crm/customer.csv").decode()
        assert "Not mine" not in customers and "C-1" in customers
        everything = "".join(zf.read(n).decode(errors="ignore") for n in names)
        header_lines = [zf.read(n).decode().splitlines()[0] for n in names if n.endswith(".csv")]
        assert not any("secret" in h or "hash" in h for h in header_lines)
    assert str(other.pk) not in everything


def test_failed_export_is_recorded(org, owner, monkeypatch, tmp_path, settings):
    settings.MEDIA_ROOT = tmp_path
    e = ReportExport.objects.create(organization=org, requested_by=owner, report_key="ar_aging")
    monkeypatch.setattr(
        services, "run_report", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
    )
    out = services.run_export_now(e.pk)
    assert out.status == ExportStatus.FAILED and out.error == "boom"
    assert services.run_export_now(e.pk).status == ExportStatus.FAILED  # rerun allowed, no crash


def test_purge_old_exports(org, owner, tmp_path, settings):
    settings.MEDIA_ROOT = tmp_path
    e = ReportExport.objects.create(organization=org, requested_by=owner, report_key="ar_aging")
    services.run_export_now(e.pk)
    from django.utils import timezone

    assert services.purge_old_exports(timezone.now() + dt.timedelta(days=30)) == 1
    assert not ReportExport.objects.exists()


def test_daily_summary_endpoint(client, data):
    r = client.get(f"{BASE}/daily-summaries/", {"date": str(data["today"])})
    assert r.status_code == 200 and r.data["sales"]["revenue"] == D("1000.00")
    assert client.get(f"{BASE}/daily-summaries/", {"date": "x"}).status_code == 400


def test_signer_rejects_other_salts():
    token = signing.TimestampSigner(salt="other").sign_object({"e": "1", "u": "2"})
    from apps.core.exceptions import NotFound

    with pytest.raises(NotFound):
        services.export_from_token(token)

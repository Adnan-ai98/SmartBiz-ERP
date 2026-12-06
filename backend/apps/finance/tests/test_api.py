from __future__ import annotations

import datetime as dt

import pytest

from apps.finance.models import Account
from tests.factories import OrganizationFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return OrganizationFactory()


@pytest.fixture
def acct(org, make_member, auth_client):
    return auth_client(make_member(org, roles=["Accountant"]), org)


def _id(org, code):
    return str(Account.objects.get(organization=org, code=code).pk)


def test_manual_entry_lifecycle(org, acct):
    today = dt.date.today().isoformat()
    body = {
        "journal": "GEN",
        "entry_date": today,
        "memo": "Rent",
        "lines": [
            {"account": _id(org, "6100"), "debit": "500"},
            {"account": _id(org, "1010"), "credit": "500"},
        ],
    }
    r = acct.post("/api/v1/finance/journal-entries/", body, format="json")
    assert r.status_code == 201, r.data
    eid = r.data["id"]
    assert r.data["status"] == "draft" and r.data["number"] in ("", None)
    r = acct.post(f"/api/v1/finance/journal-entries/{eid}/post/")
    assert r.status_code == 200 and r.data["number"].startswith("GEN-")
    assert acct.post(f"/api/v1/finance/journal-entries/{eid}/post/").status_code == 409
    assert acct.delete(f"/api/v1/finance/journal-entries/{eid}/").status_code == 409
    tb = acct.get("/api/v1/finance/reports/trial-balance/").data
    assert tb["balanced"] and str(tb["total_debit"]) == "500.00"
    r = acct.post(
        f"/api/v1/finance/journal-entries/{eid}/reverse/", {"memo": "wrong month"}, format="json"
    )
    assert r.status_code == 201 and r.data["reverses_entry"]["id"] == eid
    accounts = {a["code"]: a for a in acct.get("/api/v1/finance/accounts/").data}
    assert accounts["6100"]["balance"] == "0.00"
    ledger = acct.get(f"/api/v1/finance/accounts/{_id(org, '6100')}/ledger/").data
    assert len(ledger["lines"]) == 2


def test_period_close_via_api_blocks_posting(org, acct):
    fy = acct.get("/api/v1/finance/fiscal-years/").data[0]
    today = dt.date.today()
    period = next(
        p
        for p in fy["periods"]
        if dt.date.fromisoformat(p["start_date"]) <= today <= dt.date.fromisoformat(p["end_date"])
    )
    assert acct.post(f"/api/v1/finance/periods/{period['id']}/close/").data["status"] == "closed"
    body = {
        "entry_date": today.isoformat(),
        "lines": [
            {"account": _id(org, "6100"), "debit": "1"},
            {"account": _id(org, "1010"), "credit": "1"},
        ],
    }
    eid = acct.post("/api/v1/finance/journal-entries/", body, format="json").data["id"]
    r = acct.post(f"/api/v1/finance/journal-entries/{eid}/post/")
    assert r.status_code == 409 and r.data["error"]["code"] == "period_closed"


def test_tax_rate_validation_and_permissions(org, acct, make_member, auth_client):
    r = acct.post("/api/v1/finance/tax-rates/", {"name": "GST 18%", "rate": "18"}, format="json")
    assert r.status_code == 201
    assert (
        acct.post(
            "/api/v1/finance/tax-rates/", {"name": "Bad", "rate": "180"}, format="json"
        ).status_code
        == 400
    )
    assert (
        acct.post(
            "/api/v1/finance/tax-rates/", {"name": "GST 18%", "rate": "18"}, format="json"
        ).status_code
        == 400
    )
    rep = auth_client(make_member(org, roles=["Sales Rep"]), org)
    assert rep.get("/api/v1/finance/tax-rates/").status_code == 200  # everyone selling needs rates
    assert (
        rep.post(
            "/api/v1/finance/tax-rates/", {"name": "x", "rate": "1"}, format="json"
        ).status_code
        == 403
    )
    assert rep.get("/api/v1/finance/reports/trial-balance/").status_code == 403


def test_posting_config_rejects_unknown_role_and_foreign_account(org, acct):
    assert acct.get("/api/v1/finance/posting-config/").data["accounts"]["inventory"] == _id(
        org, "1300"
    )
    r = acct.patch(
        "/api/v1/finance/posting-config/", {"accounts": {"nope": _id(org, "1300")}}, format="json"
    )
    assert r.status_code == 400
    foreign = str(Account.objects.filter(organization=OrganizationFactory()).first().pk)
    r = acct.patch(
        "/api/v1/finance/posting-config/", {"accounts": {"inventory": foreign}}, format="json"
    )
    assert r.status_code in (400, 404)

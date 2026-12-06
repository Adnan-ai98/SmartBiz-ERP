import datetime as dt
import threading

import pytest
from django.db import connection, transaction

from apps.core.exceptions import ValidationFailed
from apps.organizations.models import Membership, NumberSequence
from apps.organizations.services import create_organization, local_today, next_document_number
from apps.organizations.signals import organization_created
from tests.factories import OrganizationFactory, UserFactory


@pytest.mark.django_db
def test_create_organization_makes_owner_membership(user):
    received = []
    handler = lambda **kw: received.append(kw["organization"])  # noqa: E731
    organization_created.connect(handler)
    try:
        org = create_organization(
            owner=user,
            name="Indus Traders",
            base_currency="pkr",
            locale="en-PK",
            timezone_name="Asia/Karachi",
            fiscal_year_start_month=7,
        )
    finally:
        organization_created.disconnect(handler)
    assert org.base_currency == "PKR"
    assert org.slug == "indus-traders"
    m = Membership.objects.get(organization=org, user=user)
    assert m.is_owner and m.status == Membership.Status.ACTIVE
    assert received == [org]


@pytest.mark.django_db
def test_create_organization_supports_any_currency(user):
    org = create_organization(
        owner=user,
        name="Acme Inc",
        base_currency="USD",
        locale="en-US",
        timezone_name="America/New_York",
        fiscal_year_start_month=1,
    )
    assert (org.base_currency, org.timezone) == ("USD", "America/New_York")


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("field", "kwargs"),
    [
        ("timezone", {"timezone_name": "Mars/Olympus"}),
        ("base_currency", {"base_currency": "RUPEE"}),
        ("locale", {"locale": "english"}),
        ("fiscal_year_start_month", {"fiscal_year_start_month": 13}),
    ],
)
def test_create_organization_validates_settings(user, field, kwargs):
    params = dict(
        owner=user,
        name="Bad",
        base_currency="USD",
        locale="en-US",
        timezone_name="UTC",
        fiscal_year_start_month=1,
    )
    params.update(kwargs)
    with pytest.raises(ValidationFailed) as exc:
        create_organization(**params)
    assert field in exc.value.field_errors


@pytest.mark.django_db
def test_slug_is_unique(user):
    a = create_organization(
        owner=user,
        name="Same",
        base_currency="USD",
        locale="en-US",
        timezone_name="UTC",
        fiscal_year_start_month=1,
    )
    b = create_organization(
        owner=user,
        name="Same",
        base_currency="USD",
        locale="en-US",
        timezone_name="UTC",
        fiscal_year_start_month=1,
    )
    assert (a.slug, b.slug) == ("same", "same-2")


@pytest.mark.django_db
def test_number_sequence_formats_and_increments(org_a, org_b):
    d = dt.date(2026, 12, 3)
    with transaction.atomic():
        assert (
            next_document_number(organization=org_a, doc_type="sales_order", prefix="SO", on_date=d)
            == "SO-2026-00001"
        )
        assert (
            next_document_number(organization=org_a, doc_type="sales_order", prefix="SO", on_date=d)
            == "SO-2026-00002"
        )
        # Independent per organization and per year
        assert (
            next_document_number(organization=org_b, doc_type="sales_order", prefix="SO", on_date=d)
            == "SO-2026-00001"
        )
        assert (
            next_document_number(
                organization=org_a, doc_type="sales_order", prefix="SO", on_date=dt.date(2027, 1, 1)
            )
            == "SO-2027-00001"
        )


@pytest.mark.django_db
def test_number_is_returned_on_rollback(org_a):
    d = dt.date(2026, 1, 5)
    with pytest.raises(RuntimeError), transaction.atomic():
        next_document_number(organization=org_a, doc_type="inv", prefix="INV", on_date=d)
        raise RuntimeError("document save failed")
    with transaction.atomic():
        assert (
            next_document_number(organization=org_a, doc_type="inv", prefix="INV", on_date=d)
            == "INV-2026-00001"
        )


@pytest.mark.django_db(transaction=True)
def test_number_requires_transaction():
    org_a = OrganizationFactory()
    with pytest.raises(RuntimeError):
        next_document_number(organization=org_a, doc_type="x", prefix="X")


@pytest.mark.django_db(transaction=True)
def test_number_sequence_concurrency_no_duplicates():
    """Many threads take numbers at once (also racing to create the first row)."""
    org = OrganizationFactory()
    results: list[str] = []
    errors: list[BaseException] = []
    lock = threading.Lock()
    start = threading.Barrier(8)

    def worker():
        try:
            start.wait()
            for _ in range(10):
                with transaction.atomic():
                    n = next_document_number(
                        organization=org, doc_type="so", prefix="SO", on_date=dt.date(2026, 6, 1)
                    )
                with lock:
                    results.append(n)
        except BaseException as e:  # pragma: no cover
            errors.append(e)
        finally:
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert len(results) == 80
    assert len(set(results)) == 80  # no duplicates
    assert sorted(results) == [f"SO-2026-{i:05d}" for i in range(1, 81)]  # and no gaps
    assert NumberSequence.objects.get(organization=org).next_value == 81


@pytest.mark.django_db
def test_local_today_uses_org_timezone(org_a, monkeypatch):
    from django.utils import timezone

    # 2026-12-03 21:30 UTC is already 2026-12-04 in Karachi (UTC+5).
    fixed = dt.datetime(2026, 12, 3, 21, 30, tzinfo=dt.UTC)
    monkeypatch.setattr(timezone, "now", lambda: fixed)
    org_a.timezone = "Asia/Karachi"
    assert local_today(org_a) == dt.date(2026, 12, 4)
    org_a.timezone = "America/New_York"
    assert local_today(org_a) == dt.date(2026, 12, 3)


@pytest.mark.django_db
def test_user_can_belong_to_many_orgs(org_a, org_b):
    u = UserFactory()
    Membership.objects.create(user=u, organization=org_a)
    Membership.objects.create(user=u, organization=org_b)
    from apps.organizations.selectors import active_memberships_for_user

    assert {m.organization for m in active_memberships_for_user(user=u)} == {org_a, org_b}

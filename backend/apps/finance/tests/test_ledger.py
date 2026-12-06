"""Double-entry rules, enforced by services AND by the database itself."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from django.db import IntegrityError, connection, transaction

from apps.finance import selectors, services
from apps.finance.models import Account, AccountingPeriod, JournalEntry, JournalLine
from apps.finance.services import credit, debit
from tests.factories import OrganizationFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return OrganizationFactory()


def acc(org, code):
    return Account.objects.get(organization=org, code=code)


def post(org, lines, **kw):
    with transaction.atomic():
        return services.post_journal_entry(
            organization=org,
            actor=None,
            journal_code=kw.pop("journal", "GEN"),
            entry_date=kw.pop("entry_date", dt.date.today()),
            lines=lines,
            **kw,
        )


def test_new_org_gets_chart_journals_and_open_fiscal_year(org):
    assert Account.objects.filter(organization=org).count() == 20
    assert services.posting_account(org, "inventory").code == "1300"
    p = services.open_period_for(org, dt.date.today())
    assert p.status == "open"
    assert AccountingPeriod.objects.filter(organization=org).count() == 12


def test_balanced_entry_posts_with_number_and_updates_balances(org):
    e = post(
        org, [debit(acc(org, "1000"), "150.00"), credit(acc(org, "3000"), "150.00")], memo="Capital"
    )
    assert e.status == "posted"
    assert e.number.startswith("GEN-")
    assert selectors.account_balance(org, acc(org, "1000")) == Decimal("150.00")
    tb = selectors.trial_balance(org)
    assert tb["balanced"] and tb["total_debit"] == Decimal("150.00")


def test_unbalanced_entry_is_rejected(org):
    with pytest.raises(services.UnbalancedEntry):
        post(org, [debit(acc(org, "1000"), "100"), credit(acc(org, "3000"), "99.99")])
    assert not JournalEntry.objects.filter(organization=org).exists()


def test_negative_amounts_flip_sides(org):
    e = post(org, [debit(acc(org, "1300"), "-40"), credit(acc(org, "6900"), "-40")])
    lines = {ln.account.code: ln for ln in e.lines.select_related("account")}
    assert lines["1300"].credit == Decimal("40.00") and lines["6900"].debit == Decimal("40.00")


@pytest.mark.django_db(transaction=True)
def test_posting_outside_transaction_is_a_programming_error():
    org = OrganizationFactory()
    with pytest.raises(RuntimeError):
        services.post_journal_entry(
            organization=org,
            actor=None,
            journal_code="GEN",
            entry_date=dt.date.today(),
            lines=[debit(acc(org, "1000"), 1), credit(acc(org, "3000"), 1)],
        )


def test_other_orgs_account_is_rejected(org):
    other = OrganizationFactory()
    with pytest.raises(Exception):  # noqa: B017 - NotFound/ValidationFailed, never a post
        post(org, [debit(acc(other, "1000"), 10), credit(acc(org, "3000"), 10)])


def test_same_source_cannot_post_twice(org):
    src = "11111111-1111-7111-8111-111111111111"
    post(
        org,
        [debit(acc(org, "1000"), 5), credit(acc(org, "3000"), 5)],
        source_type="test_doc",
        source_id=src,
    )
    with pytest.raises(services.AlreadyPosted):
        post(
            org,
            [debit(acc(org, "1000"), 5), credit(acc(org, "3000"), 5)],
            source_type="test_doc",
            source_id=src,
        )


def test_closed_period_blocks_posting_and_reopen_allows_it(org, make_member):
    user = make_member(org, owner=True)
    period = services.open_period_for(org, dt.date.today())
    services.set_period_status(organization=org, actor=user, period_id=period.pk, status="closed")
    with pytest.raises(services.PeriodClosed):
        post(org, [debit(acc(org, "1000"), 1), credit(acc(org, "3000"), 1)])
    services.set_period_status(organization=org, actor=user, period_id=period.pk, status="open")
    post(org, [debit(acc(org, "1000"), 1), credit(acc(org, "3000"), 1)])


def test_reversal_mirrors_and_links_both_ways(org):
    e = post(org, [debit(acc(org, "6100"), "75"), credit(acc(org, "1000"), "75")])
    rev = services.reverse_journal_entry(
        organization=org, actor=None, entry_id=e.pk, memo="mistake"
    )
    e.refresh_from_db()
    assert e.reversed_by_entry_id == rev.pk and rev.reverses_entry_id == e.pk
    assert selectors.account_balance(org, acc(org, "6100")) == 0
    with pytest.raises(services.BusinessRuleViolation):
        services.reverse_journal_entry(organization=org, actor=None, entry_id=e.pk)


# ---------------------------------------------------------------- database-level guarantees
def test_db_rejects_editing_posted_lines(org):
    e = post(org, [debit(acc(org, "1000"), 10), credit(acc(org, "3000"), 10)])
    line = e.lines.first()
    with pytest.raises(IntegrityError), transaction.atomic():
        JournalLine.objects.filter(pk=line.pk).update(debit=Decimal("999"))
    with pytest.raises(IntegrityError), transaction.atomic():
        JournalLine.objects.filter(pk=line.pk).delete()


def test_db_rejects_editing_or_deleting_posted_entry(org):
    e = post(org, [debit(acc(org, "1000"), 10), credit(acc(org, "3000"), 10)])
    with pytest.raises(IntegrityError), transaction.atomic():
        JournalEntry.objects.filter(pk=e.pk).update(memo="changed")
    with pytest.raises(IntegrityError), transaction.atomic():
        JournalEntry.objects.filter(pk=e.pk).delete()


def test_db_rejects_adding_a_line_to_posted_entry(org):
    e = post(org, [debit(acc(org, "1000"), 10), credit(acc(org, "3000"), 10)])
    with pytest.raises(IntegrityError), transaction.atomic():
        JournalLine.objects.create(
            organization=org, entry=e, line_no=9, account=acc(org, "1000"), debit=1
        )


def test_db_rejects_line_with_both_sides(org):
    e = post(org, [debit(acc(org, "1000"), 10), credit(acc(org, "3000"), 10)])
    with pytest.raises(IntegrityError), transaction.atomic():
        JournalLine.objects.create(
            organization=org, entry_id=e.pk, line_no=3, account=acc(org, "1000"), debit=1, credit=1
        )


@pytest.mark.django_db(transaction=True)
def test_db_balance_trigger_rejects_unbalanced_posted_entry_at_commit():
    """Even raw SQL that bypasses the services can't commit an unbalanced posted entry."""
    org = OrganizationFactory()
    from apps.finance.models import Journal

    gen = Journal.objects.get(organization=org, code="GEN")
    with pytest.raises(IntegrityError), transaction.atomic():
        period = services.open_period_for(org, dt.date.today())
        e = JournalEntry.objects.create(
            organization=org, journal=gen, entry_date=dt.date.today(), period=period
        )
        JournalLine.objects.create(
            organization=org, entry=e, line_no=1, account=acc(org, "1000"), debit=10
        )
        JournalLine.objects.create(
            organization=org, entry=e, line_no=2, account=acc(org, "3000"), credit=9
        )
        JournalEntry.objects.filter(pk=e.pk).update(status="posted", number="GEN-X-1")
        with connection.cursor() as cur:
            cur.execute("SET CONSTRAINTS ALL IMMEDIATE")


def test_draft_entries_can_change_until_posted(org, make_member):
    user = make_member(org, owner=True)
    data = {
        "journal": "GEN",
        "entry_date": dt.date.today(),
        "memo": "draft",
        "lines": [
            {"account": acc(org, "6100").pk, "debit": "30", "credit": "0"},
            {"account": acc(org, "1000").pk, "debit": "0", "credit": "20"},
        ],
    }
    e = services.save_draft_entry(organization=org, actor=user, data=data)
    with pytest.raises(services.UnbalancedEntry):
        services.post_draft_entry(organization=org, actor=user, entry_id=e.pk)
    data["lines"][1]["credit"] = "30"
    services.save_draft_entry(organization=org, actor=user, data=data, entry_id=e.pk)
    posted = services.post_draft_entry(organization=org, actor=user, entry_id=e.pk)
    assert posted.status == "posted" and posted.lines.count() == 2
    with pytest.raises(services.EntryImmutable):
        services.save_draft_entry(organization=org, actor=user, data=data, entry_id=e.pk)


def test_base_currency_locked_after_first_posting(org, make_member):
    from apps.core.exceptions import BusinessRuleViolation
    from apps.organizations.admin_services import update_organization

    user = make_member(org, owner=True)
    update_organization(organization=org, actor=user, data={"base_currency": "EUR"})
    post(org, [debit(acc(org, "1000"), 1), credit(acc(org, "3000"), 1)])
    with pytest.raises(BusinessRuleViolation):
        update_organization(organization=org, actor=user, data={"base_currency": "GBP"})


def test_fiscal_year_follows_org_start_month():
    org = OrganizationFactory(fiscal_year_start_month=7)
    start, end = services.fiscal_year_bounds(org, dt.date(2026, 3, 15))
    assert (start, end) == (dt.date(2025, 7, 1), dt.date(2026, 6, 30))
    fy = services.ensure_fiscal_year(org, dt.date(2026, 3, 15))
    assert fy.periods.count() == 12

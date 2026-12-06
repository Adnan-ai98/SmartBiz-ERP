"""Helpers for Phase 4 document-flow tests (sales and procurement)."""

from __future__ import annotations

import datetime as dt
import threading
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from django.db import close_old_connections, connection, transaction

D = Decimal


def balance(org: Any, role: str) -> Decimal:
    """Signed ledger balance (normal direction) of the account behind a posting role."""
    from apps.finance import selectors
    from apps.finance.services import posting_account

    return selectors.account_balance(org, posting_account(org, role))


def ledger_lines(entry_id: Any) -> dict[str, tuple[Decimal, Decimal]]:
    """{account code: (debit, credit)} for one journal entry."""
    from apps.finance.models import JournalLine

    out: dict[str, tuple[Decimal, Decimal]] = {}
    for ln in JournalLine.objects.filter(entry_id=entry_id).select_related("account"):
        d, c = out.get(ln.account.code, (D(0), D(0)))
        out[ln.account.code] = (d + ln.debit, c + ln.credit)
    return out


def trial_balance_ok(org: Any) -> bool:
    from apps.finance.selectors import trial_balance

    tb = trial_balance(org)
    return tb["total_debit"] == tb["total_credit"]


def tax_rate(org: Any, pct: str = "10") -> Any:
    from apps.finance.models import TaxRate
    from apps.finance.services import posting_account

    return TaxRate.objects.create(
        organization=org,
        name=f"Tax {pct}%",
        rate=D(pct),
        sales_tax_account=posting_account(org, "output_tax"),
        purchase_tax_account=posting_account(org, "input_tax"),
    )


def opening_stock(org: Any, product: Any, qty: str, cost: str) -> None:
    with transaction.atomic():
        _opening(org, product, qty, cost)


def _opening(org: Any, product: Any, qty: str, cost: str) -> None:
    from apps.inventory.models import Warehouse
    from apps.inventory.services import record_opening_stock

    record_opening_stock(
        organization=org,
        actor=None,  # type: ignore[arg-type]
        product_id=product.pk,
        warehouse_id=Warehouse.objects.get(organization=org, is_default=True).pk,
        quantity=D(qty),
        unit_cost=D(cost),
        movement_date=dt.date.today(),
    )


def payment_method(org: Any, category: str = "bank_transfer") -> Any:
    from apps.finance.models import PaymentMethod

    return PaymentMethod.objects.filter(organization=org, category=category).first()


def race(n: int, fn: Callable[[int], Any]) -> list[Any]:
    """Run fn(i) in n threads released at the same moment; return results or exceptions."""
    barrier = threading.Barrier(n)
    results: list[Any] = [None] * n

    def run(i: int) -> None:
        try:
            barrier.wait()
            with transaction.atomic():
                results[i] = fn(i)
        except Exception as exc:
            results[i] = exc
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    close_old_connections()
    return results


def service_invoice(
    org: Any,
    actor: Any,
    customer: Any,
    amount: str,
    *,
    invoice_date: dt.date | None = None,
    due_date: dt.date | None = None,
    product: Any = None,
) -> Any:
    """Create and post a one-line invoice for a service product (no stock involved)."""
    from apps.finance.services import ensure_fiscal_year
    from apps.sales import services
    from tests.isolation import make_product

    day = invoice_date or dt.date.today()
    ensure_fiscal_year(org, day)
    product = product or make_product(org, sku=f"SVC-{amount}-{day}", product_type="service")
    inv = services.save_invoice(
        organization=org,
        actor=actor,
        data={
            "customer": customer,
            "invoice_date": day,
            "due_date": due_date or day,
            "lines": [{"product": product, "quantity": 1, "unit_price": D(amount)}],
        },
    )
    return services.post_invoice(organization=org, actor=actor, invoice_id=inv.pk)


def expense_bill(
    org: Any, actor: Any, supplier: Any, amount: str, *, bill_date: dt.date, due_date: dt.date
) -> Any:
    from apps.finance.models import Account
    from apps.finance.services import ensure_fiscal_year
    from apps.procurement import services

    ensure_fiscal_year(org, bill_date)
    rent = Account.objects.get(organization=org, code="6100")
    bill = services.save_bill(
        organization=org,
        actor=actor,
        data={
            "supplier": supplier,
            "bill_date": bill_date,
            "due_date": due_date,
            "lines": [
                {
                    "expense_account": rent,
                    "description": "Rent",
                    "quantity": 1,
                    "unit_cost": D(amount),
                }
            ],
        },
    )
    return services.post_bill(organization=org, actor=actor, bill_id=bill.pk)

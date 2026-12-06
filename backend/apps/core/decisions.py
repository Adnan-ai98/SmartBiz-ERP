"""
Business decisions and their status.

Some business rules were proposed but not yet approved (see the docs,
SYSTEM_ARCHITECTURE §11). Code that would have to *pick* an answer for such a
decision does not guess: it calls ``require_decision`` and the request fails
with 409 ``decision_pending``, naming the decision. Everything that works the
same whatever the answer keeps working.

When a decision is approved: set its ``status`` to "approved", implement the
approved behaviour where ``require_decision(<id>)`` is called, and update the
tests that assert ``decision_pending``. ``grep -rn 'require_decision("D11"'``
lists every place.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .exceptions import BusinessRuleViolation


@dataclass(frozen=True)
class Decision:
    id: str
    title: str
    question: str
    blocked: str  # what is blocked until it is decided
    status: str = "pending"  # "pending" | "approved"
    resolution: str = ""  # the approved rule, once decided


DECISIONS: dict[str, Decision] = {
    "D11": Decision(
        id="D11",
        title="Purchase price variance policy",
        question=(
            "When a supplier bill's unit cost differs from the goods receipt cost, how is the "
            "difference split between inventory value and the Purchase Price Variance account, "
            "and above which tolerance does it need approval?"
        ),
        blocked="Posting a supplier bill whose stock-line unit cost differs from the receipt cost.",
        status="approved",
        resolution=(
            "Approved 2026-12-04. Variance per stock line vs the goods receipt cost; the share "
            "still on hand revalues inventory (weighted average), the sold/consumed share goes "
            "to Purchase Price Variance. Up to and including the organization's tolerance "
            "(default 5%) posts automatically; above it needs approval with "
            "procurement.approve_price_variance."
        ),
    ),
    "D12": Decision(
        id="D12",
        title="Invoicing stock items before delivery",
        question=(
            "May stock lines be invoiced before they are delivered (and if so, how is the "
            "revenue for undelivered goods treated)?"
        ),
        blocked=(
            "Invoicing a stock line for more than its delivered, not yet invoiced quantity, "
            "and invoicing stock products without a sales order delivery."
        ),
        status="approved",
        resolution=(
            "Approved 2026-12-04. Stock lines can be invoiced only up to delivered (net of "
            "returns) minus already invoiced; stock products need a delivered sales order "
            "line. Service and non-stock lines keep their existing rules."
        ),
    ),
}


class DecisionPending(BusinessRuleViolation):
    code = "decision_pending"
    default_message = "This depends on a business decision that has not been made yet."


def is_decided(decision_id: str) -> bool:
    return DECISIONS[decision_id].status == "approved"


def require_decision(decision_id: str, *, details: dict[str, Any] | None = None) -> None:
    """Raise DecisionPending unless ``decision_id`` has been approved."""
    d = DECISIONS[decision_id]
    if d.status == "approved":
        return
    raise DecisionPending(
        f"Decision {d.id} ({d.title}) is still pending. {d.blocked}",
        details={"decision": d.id, "title": d.title, **(details or {})},
    )


def decision_records() -> list[dict[str, str]]:
    """Every decision with its status (the dashboard shows only the pending ones)."""
    return [
        {
            "id": d.id,
            "title": d.title,
            "question": d.question,
            "blocked": d.blocked,
            "status": d.status,
            "resolution": d.resolution,
        }
        for d in DECISIONS.values()
    ]

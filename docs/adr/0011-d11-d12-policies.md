# 0011 D11 purchase price variance and D12 invoicing after delivery

**Status:** approved by the owner on 2026-12-04 and implemented. (Until then both were
blocked with 409 `decision_pending`; `apps/core/decisions.py` now lists them as approved,
and the dashboard no longer shows them.)

## D11: purchase price variance

**Rule.** When a supplier bill line for received stock has a unit cost different from the
goods receipt cost:

1. The receipt cost is the baseline. GRNI is always cleared at the receipt value of the
   billed quantity (`quantity x receipt cost`; the last bill on a receipt line takes the
   exact remainder, so GRNI ends at 0.00).
2. Variance = billed line subtotal - receipt value of the billed quantity.
3. On-hand share = min(on hand of the product in the receiving warehouse, billed quantity)
   / billed quantity, read under the stock-level row lock.
4. To inventory = round(variance x on-hand share, 2): a revaluation movement (quantity 0)
   on the receiving warehouse, so the weighted average cost is recomputed. A reduction
   never takes the stock value below zero.
5. To Purchase Price Variance (posting role `price_variance`, account 5100 in the default
   chart) = variance - to inventory. PPV takes the rounding, so the entry always balances.
6. Everything is part of the bill's single journal entry (journal `PUR`, source
   `supplier_bill`); the revaluation movement is linked to that entry.

Example (DATABASE_SCHEMA §8.5): receive 100 @ 500, deliver 40, bill 100 @ 520 + 18% tax:
Dr GRNI 50,000; Dr Inventory 1,200; Dr PPV 800; Dr Input tax 9,360 / Cr AP 61,360.
60 units remain at an average of 520.

**Tolerance and approval.** Per line, |billed - receipt| / receipt x 100 is compared with
`Organization.price_variance_tolerance_percent` (default 5, editable in organization
settings, 0 to 100). Up to and including the tolerance the bill posts automatically. Above
it (or any price on goods received at zero cost) the bill's `variance_status` is
`pending_approval` and posting returns 409 `price_variance_requires_approval` until a user
with `procurement.approve_price_variance` approves it
(`POST /procurement/bills/{id}/approve-variance/`). Rejecting
(`.../reject-variance/`, comment required) makes posting return 409
`price_variance_rejected`. Saving the bill again re-assesses it and clears any earlier
decision, so what was approved is exactly what gets posted. The calculation, status,
approver, time and comment are stored on the bill and its lines and written to the audit
log (`bill_saved`, `price_variance_approved`/`_rejected`, `bill_posted` with the split).

Who approves: Owners, and the Accountant system role. The Purchasing Officer role, which
creates bills, is excluded on purpose. Custom roles can be given the permission.

Separation of duties (added 2026-12-04 at the owner's request): the user who created the
bill or last edited it can never approve or reject its variance, whatever their role,
Owners included. `decide_price_variance` enforces it (403
`price_variance_self_approval`), so it holds for the API, the UI and any other caller.
Deciding does not change the bill's last editor. The bill API returns `created_by` and
`updated_by`, and the bill screen hides Approve/Reject from those two users.

**Duplicates and concurrency.** The bill row is locked and must be a draft; receipt lines
and stock levels are locked; a revaluation movement is unique per bill line
(`movement_one_per_source_line`); the post endpoint takes an `Idempotency-Key`.

## D12: invoicing stock items after delivery

**Rule.** A stock line can be invoiced only up to delivered (net of customer returns)
minus already invoiced (net of credit notes). A stocked product cannot be invoiced without
a delivered sales order line. Service and non-stock lines keep their rule (ordered minus
invoiced on an order; free on a direct invoice).

Enforced in the service layer twice: when a draft is saved (400 with a field error) and
again when it is posted, with the order lines locked `SELECT ... FOR UPDATE` (409
`invoice_exceeds_delivery` or `stock_invoice_requires_delivery`). Two drafts for the same
delivered quantity, or concurrent posts, can therefore never invoice more than was
delivered. Accounting is unchanged: COGS at delivery, AR / revenue / output tax at invoice.

## Limits

- The on-hand share uses the product's current quantity in the receiving warehouse. Stock
  transferred to another warehouse before the bill counts as consumed (its share goes to PPV).
- Landed costs (freight, duty) are still out of scope.
- One approval covers every above-tolerance line on the bill.

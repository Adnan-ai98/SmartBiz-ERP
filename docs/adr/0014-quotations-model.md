# 0014 Quotations as their own model

**Status:** accepted (2026-12-04). Deviation from DATABASE_SCHEMA, which suggested a
`kind=quotation` flag on `SalesOrder`.

**Decision.** `Quotation` and `QuotationLine` are separate tables. Accepting a quotation
creates a draft sales order and links it one-to-one.

**Why.** Quotations have their own states (draft, sent, accepted, rejected, expired), a
validity date and no stock or posting effects. Keeping them out of `SalesOrder` keeps the
order's constraints, posting code and reports free of "unless it is a quote" checks.

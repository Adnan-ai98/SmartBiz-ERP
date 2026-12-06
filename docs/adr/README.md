# Architecture decision records

Decisions D1–D12 were made in the architecture document
(`SYSTEM_ARCHITECTURE.md` §14 in the project documentation). This folder records them in
short form and adds the decisions taken while building.

| # | Decision | Status |
|---|---|---|
| D1 | Shared schema, `organization_id` on every tenant row, defence in depth | Accepted |
| D2 | Users join organizations through `Membership` (many-to-many) | Accepted |
| D3 | Access token in memory, refresh token in an HttpOnly cookie | Accepted |
| D4 | UUID primary keys (v7) | Accepted |
| D5 | Provider-agnostic AI adapter, Gemini first | Accepted, see [0005](0005-gemini-provider.md) |
| D6 | Weighted average inventory cost | Accepted |
| D7 | One base currency per organization, any ISO 4217 code | Accepted |
| D8 | Generic payroll components, no statutory rules | Accepted |
| D9 | Self-hosted n8n | Accepted |
| D10 | Read-only AI tools in v1 | Accepted |
| D11 | Purchase price variance and valuation | **Approved 2026-12-04**, implemented, see [0011](0011-d11-d12-policies.md) |
| D12 | Revenue/COGS timing for stock items | **Approved 2026-12-04** (stock invoiced only after delivery), implemented, see [0011](0011-d11-d12-policies.md) |
| 0013 | Postgres Row-Level Security | Not adopted in v1, see [0013](0013-row-level-security.md) |
| 0014 | Quotations as their own model | Accepted, see [0014](0014-quotations-model.md) |
| 0015 | Report registry and signed export links | Accepted, see [0015](0015-reports-and-exports.md) |

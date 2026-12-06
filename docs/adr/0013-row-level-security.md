# 0013 Postgres Row-Level Security

**Status:** evaluated in Phase 7; not adopted for v1 (2026-12-04).

**Context.** Risk R1 (cross-tenant leak) asked for an evaluation of Postgres RLS as an extra
safety net on top of the application layers.

**What protects tenants today.**
1. Every tenant view inherits `TenantScopedViewSet`/`TenantAPIView`, which resolves the
   organization from the membership, never from the request body.
2. Querysets start from the organization; foreign keys in input are validated against it.
3. Composite constraints and triggers on the most sensitive relations (journal lines,
   stock movements).
4. `tests/test_tenant_isolation.py` calls every tenant URL as a member of another
   organization and expects 404 or 403; a new URL that is missing from the harness fails
   the build.

**Why not RLS now.**
- One database role serves the web, Celery and migrations. RLS would need a per-transaction
  `SET LOCAL app.organization_id` in the web request, every Celery task, management
  commands and the outbox dispatcher, which works across tenants by design.
- A forgotten `SET LOCAL` fails as an empty result rather than an error, which is harder to
  notice than the 404 tests above.
- Cross-tenant jobs (dispatcher, overdue scan, purge) would need a second, RLS-exempt role.

**Revisit when** another program reads the database directly (a BI tool, a second
service), or when raw SQL reporting grows. The plan then: a separate `smartbiz_app` role
with RLS policies `organization_id = current_setting('app.organization_id')::uuid` on
tenant tables, a middleware and Celery signal that set it, and a `smartbiz_system` role
for cross-tenant jobs.

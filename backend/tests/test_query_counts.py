"""N+1 guard (Phase 7 hardening): a list endpoint must use the same number of
queries for 2 rows as for 6. Runs over every tenant list endpoint that has a
row factory in the isolation harness, so new endpoints are covered too."""

from __future__ import annotations

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from tests.factories import OrganizationFactory
from tests.isolation import TENANT_ENDPOINTS

LISTS = sorted(n for n, f in TENANT_ENDPOINTS.items() if n.endswith("-list") and f)


@pytest.mark.django_db
@pytest.mark.parametrize("name", LISTS)
def test_list_query_count_does_not_grow_with_rows(name, make_member, auth_client):
    org = OrganizationFactory()
    client = auth_client(make_member(org, owner=True), org)
    factory = TENANT_ENDPOINTS[name]
    url = reverse(name)

    def count() -> int:
        with CaptureQueriesContext(connection) as ctx:
            r = client.get(url)
        assert r.status_code == 200, (name, r.status_code)
        return len(ctx.captured_queries)

    for _ in range(2):
        factory(org)
    few = count()
    for _ in range(4):
        factory(org)
    many = count()
    assert many <= few, f"{name}: {few} queries for 2 rows, {many} for 6 (N+1)"

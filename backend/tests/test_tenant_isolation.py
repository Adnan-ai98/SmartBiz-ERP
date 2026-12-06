"""Org A's user can never see or touch Org B's data through any tenant endpoint."""

from __future__ import annotations

from typing import Any

import pytest
from django.urls import URLPattern, URLResolver, get_resolver, reverse

from apps.organizations.context import OrganizationContextMixin
from tests.factories import OrganizationFactory
from tests.isolation import TENANT_ENDPOINTS


def _walk(patterns: list[Any]) -> list[URLPattern]:
    out: list[URLPattern] = []
    for p in patterns:
        if isinstance(p, URLResolver):
            out.extend(_walk(p.url_patterns))
        elif isinstance(p, URLPattern):
            out.append(p)
    return out


def _view_class(p: URLPattern) -> type | None:
    cb = p.callback
    return getattr(cb, "cls", None) or getattr(cb, "view_class", None)


def tenant_routes() -> list[tuple[str, URLPattern]]:
    routes = []
    for p in _walk(get_resolver().url_patterns):
        cls = _view_class(p)
        if cls and issubclass(cls, OrganizationContextMixin) and p.name:
            routes.append((p.name, p))
    return sorted(routes, key=lambda r: r[0])


def _methods(p: URLPattern) -> list[str]:
    actions = getattr(p.callback, "actions", None)
    if actions:
        return [m for m in actions if m not in ("options", "head")]
    cls = _view_class(p)
    return [m for m in ("get", "post", "patch", "put", "delete") if hasattr(cls, m)]


ROUTES = tenant_routes()


def test_every_tenant_endpoint_is_in_the_harness():
    names = {n for n, _ in ROUTES}
    missing = names - set(TENANT_ENDPOINTS)
    assert not missing, f"Add these tenant endpoints to tests/isolation.py: {sorted(missing)}"
    assert len(names) >= 10


@pytest.fixture
def two_orgs(db, make_member):
    a, b = OrganizationFactory(name="Alpha"), OrganizationFactory(name="Bravo")
    user_a = make_member(a, owner=True)  # owner = every permission, so only tenancy can block
    make_member(b, owner=True)
    return a, b, user_a


@pytest.mark.django_db
@pytest.mark.parametrize(("name", "pattern"), ROUTES, ids=[n for n, _ in ROUTES])
def test_foreign_org_header_is_404(two_orgs, auth_client, name, pattern):
    _a, b, user_a = two_orgs
    factory = TENANT_ENDPOINTS[name]
    kwargs = {"pk": factory(b)} if "pk" in pattern.pattern.regex.groupindex else {}
    url = reverse(name, kwargs=kwargs)
    client = auth_client(user_a, b)  # A's user pretends to be in B
    for method in _methods(pattern):
        r = getattr(client, method)(url, {}, format="json")
        assert r.status_code == 404, (method, url, r.status_code)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("name", "pattern"),
    [r for r in ROUTES if "pk" in r[1].pattern.regex.groupindex],
    ids=[n for n, p in ROUTES if "pk" in p.pattern.regex.groupindex],
)
def test_foreign_object_ids_are_404_in_own_org(two_orgs, auth_client, name, pattern):
    a, b, user_a = two_orgs
    foreign_pk = TENANT_ENDPOINTS[name](b)
    url = reverse(name, kwargs={"pk": foreign_pk})
    client = auth_client(user_a, a)  # correct org header, but B's object id
    for method in _methods(pattern):
        r = getattr(client, method)(url, {}, format="json")
        assert r.status_code == 404, (method, url, r.status_code)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "name", [n for n, p in ROUTES if n.endswith("-list") and TENANT_ENDPOINTS.get(n)]
)
def test_lists_never_contain_other_org_rows(two_orgs, auth_client, name):
    a, b, user_a = two_orgs
    factory = TENANT_ENDPOINTS[name]
    mine, theirs = str(factory(a)), str(factory(b))
    r = auth_client(user_a, a).get(reverse(name))
    assert r.status_code == 200
    rows = r.data["results"] if isinstance(r.data, dict) else r.data
    ids = {str(row["id"]) for row in rows}
    assert mine in ids and theirs not in ids

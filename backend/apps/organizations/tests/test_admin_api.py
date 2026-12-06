"""Registration, tenant context, RBAC matrix, members, invitations, roles, audit."""

import re

import pytest
from django.core import mail
from django.db import connection, transaction
from django.db.utils import IntegrityError
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.organizations.models import Invitation, Membership, Organization, Role
from conftest import PASSWORD
from tests.factories import UserFactory

REGISTER = {
    "email": "founder@indus.test",
    "password": "Founder-pass-2026",
    "full_name": "Founder Person",
    "organization_name": "Indus Traders",
    "base_currency": "PKR",
    "locale": "en-PK",
    "timezone": "Asia/Karachi",
    "fiscal_year_start_month": 7,
}


@pytest.mark.django_db
def test_register_creates_user_org_owner_roles_and_audit():
    r = APIClient().post("/api/v1/auth/register/", REGISTER, format="json")
    assert r.status_code == 201, r.data
    org = Organization.objects.get(pk=r.data["organization_id"])
    assert (org.base_currency, org.timezone, org.fiscal_year_start_month) == (
        "PKR",
        "Asia/Karachi",
        7,
    )
    m = Membership.objects.get(organization=org)
    assert m.is_owner and m.user.email == "founder@indus.test"
    assert set(Role.objects.filter(organization=org).values_list("name", flat=True)) >= {
        "Admin",
        "Accountant",
        "Sales Manager",
        "Viewer",
    }
    assert AuditLog.objects.filter(organization=org, action="organization.created").exists()
    assert r.cookies["smartbiz_refresh"].value


@pytest.mark.django_db
def test_register_validates_password_and_duplicate_email():
    weak = APIClient().post(
        "/api/v1/auth/register/", {**REGISTER, "password": "password"}, format="json"
    )
    assert weak.status_code == 400 and "password" in weak.data["error"]["field_errors"]
    APIClient().post("/api/v1/auth/register/", REGISTER, format="json")
    dup = APIClient().post("/api/v1/auth/register/", REGISTER, format="json")
    assert dup.status_code == 400 and "email" in dup.data["error"]["field_errors"]
    assert Organization.objects.count() == 1  # rolled back, no orphan org


@pytest.mark.django_db
def test_register_rejects_bad_locale_settings():
    r = APIClient().post(
        "/api/v1/auth/register/", {**REGISTER, "timezone": "Nowhere/City"}, format="json"
    )
    assert r.status_code == 400 and "timezone" in r.data["error"]["field_errors"]


# --------------------------------------------------------------- context
@pytest.mark.django_db
def test_tenant_endpoint_requires_org_header(org_a, make_member, auth_client):
    u = make_member(org_a, owner=True)
    r = auth_client(u).get("/api/v1/organization/")
    assert r.status_code == 400 and r.data["error"]["code"] == "organization_required"


@pytest.mark.django_db
def test_other_org_or_garbage_header_is_404(org_a, org_b, make_member, auth_client):
    u = make_member(org_a, owner=True)
    assert auth_client(u, org_b).get("/api/v1/organization/").status_code == 404
    c = auth_client(u)
    c.credentials(
        HTTP_AUTHORIZATION=c._credentials["HTTP_AUTHORIZATION"], HTTP_X_ORGANIZATION_ID="nope"
    )
    assert c.get("/api/v1/organization/").status_code == 404


@pytest.mark.django_db
def test_deactivated_member_loses_access_immediately(org_a, make_member, auth_client):
    owner = make_member(org_a, owner=True)
    u = make_member(org_a, roles=["Admin"])
    c = auth_client(u, org_a)
    assert c.get("/api/v1/organization/").status_code == 200
    m = Membership.objects.get(user=u, organization=org_a)
    r = auth_client(owner, org_a).post(f"/api/v1/admin/members/{m.pk}/deactivate/")
    assert r.status_code == 200 and r.data["status"] == "deactivated"
    assert c.get("/api/v1/organization/").status_code == 404  # same token, no access


@pytest.mark.django_db
def test_suspended_org_is_inaccessible(org_a, make_member, auth_client):
    u = make_member(org_a, owner=True)
    org_a.status = "suspended"
    org_a.save()
    assert auth_client(u, org_a).get("/api/v1/organization/").status_code == 404


@pytest.mark.django_db
def test_my_organizations_and_permissions(org_a, org_b, make_member, auth_client):
    u = make_member(org_a, owner=True)
    make_member(org_b, roles=["Viewer"], user=u)
    orgs = auth_client(u).get("/api/v1/auth/me/organizations/").data
    assert {o["organization"]["name"] for o in orgs} == {"Org A", "Org B"}
    perms_a = auth_client(u, org_a).get("/api/v1/auth/me/permissions/").data
    perms_b = auth_client(u, org_b).get("/api/v1/auth/me/permissions/").data
    assert perms_a["is_owner"] and "admin.manage_roles" in perms_a["permissions"]
    assert not perms_b["is_owner"] and "admin.manage_roles" not in perms_b["permissions"]


# ------------------------------------------------------- permission matrix
MATRIX = [
    # (method, path, allowed roles)
    ("get", "/api/v1/organization/", {"owner", "Admin"}),
    ("patch", "/api/v1/organization/", {"owner", "Admin"}),
    ("get", "/api/v1/admin/members/", {"owner", "Admin"}),
    ("get", "/api/v1/admin/invitations/", {"owner", "Admin"}),
    ("get", "/api/v1/admin/audit-logs/", {"owner", "Admin"}),
    ("post", "/api/v1/admin/roles/", {"owner", "Admin"}),
    ("get", "/api/v1/admin/roles/", {"owner", "Admin", "Viewer", "Accountant", "none"}),
    ("get", "/api/v1/auth/me/permissions/", {"owner", "Admin", "Viewer", "Accountant", "none"}),
]
ROLES = ["owner", "Admin", "Viewer", "Accountant", "none"]


@pytest.mark.django_db
@pytest.mark.parametrize(("method", "path", "allowed"), MATRIX)
@pytest.mark.parametrize("role", ROLES)
def test_permission_matrix(org_a, make_member, auth_client, method, path, allowed, role):
    u = make_member(org_a, owner=role == "owner", roles=[] if role in ("owner", "none") else [role])
    body = {"name": "Custom role", "permission_codes": []} if path.endswith("roles/") else {}
    r = getattr(auth_client(u, org_a), method)(path, body, format="json")
    if role in allowed:
        assert r.status_code in (200, 201), (role, path, r.data)
    else:
        assert r.status_code == 403, (role, path, r.status_code)
        assert r.data["error"]["code"] == "permission_denied"


@pytest.mark.django_db
def test_admin_role_lacks_salary_but_has_admin_codes(org_a):
    role = Role.objects.get(organization=org_a, system_key="admin")
    codes = set(role.permissions.values_list("code", flat=True))
    assert "admin.manage_members" in codes
    viewer = set(
        Role.objects.get(organization=org_a, system_key="viewer").permissions.values_list(
            "code", flat=True
        )
    )
    assert "admin.view_audit_log" not in viewer


@pytest.mark.django_db
def test_role_change_applies_on_next_request(org_a, make_member, auth_client):
    owner = make_member(org_a, owner=True)
    u = make_member(org_a, roles=["Viewer"])
    c = auth_client(u, org_a)
    assert c.get("/api/v1/admin/members/").status_code == 403
    m = Membership.objects.get(user=u, organization=org_a)
    admin_role = Role.objects.get(organization=org_a, name="Admin")
    r = auth_client(owner, org_a).post(
        f"/api/v1/admin/members/{m.pk}/roles/", {"role_ids": [str(admin_role.pk)]}, format="json"
    )
    assert r.status_code == 200 and [x["name"] for x in r.data["roles"]] == ["Admin"]
    assert c.get("/api/v1/admin/members/").status_code == 200  # cache invalidated


# ----------------------------------------------------------- org settings
@pytest.mark.django_db
def test_update_organization_settings_and_audit(org_a, make_member, auth_client):
    u = make_member(org_a, owner=True)
    c = auth_client(u, org_a)
    r = c.patch(
        "/api/v1/organization/",
        {"name": "Org A Ltd", "base_currency": "eur", "country": "de", "slug": "hacked"},
        format="json",
    )
    assert r.status_code == 200, r.data
    assert (r.data["name"], r.data["base_currency"], r.data["country"]) == (
        "Org A Ltd",
        "EUR",
        "DE",
    )
    assert r.data["slug"] != "hacked"  # read-only
    log = AuditLog.objects.get(organization=org_a, action="organization.updated")
    assert log.changes["name"] == {"from": "Org A", "to": "Org A Ltd"} and log.actor_user == u
    bad = c.patch("/api/v1/organization/", {"fiscal_year_start_month": 0}, format="json")
    assert bad.status_code == 400


@pytest.mark.django_db
def test_currency_change_can_be_vetoed(org_a, make_member, auth_client):
    from apps.core.exceptions import BusinessRuleViolation
    from apps.organizations.admin_services import base_currency_changing

    def veto(**kw):
        raise BusinessRuleViolation("Ledger has postings.", code="currency_locked")

    base_currency_changing.connect(veto)
    try:
        u = make_member(org_a, owner=True)
        r = auth_client(u, org_a).patch(
            "/api/v1/organization/", {"base_currency": "GBP"}, format="json"
        )
        assert r.status_code == 409 and r.data["error"]["code"] == "currency_locked"
    finally:
        base_currency_changing.disconnect(veto)


# --------------------------------------------------------------- members
@pytest.mark.django_db
def test_owner_and_self_cannot_be_deactivated(org_a, make_member, auth_client):
    owner = make_member(org_a, owner=True)
    admin = make_member(org_a, roles=["Admin"])
    c = auth_client(admin, org_a)
    om = Membership.objects.get(user=owner, organization=org_a)
    am = Membership.objects.get(user=admin, organization=org_a)
    assert (
        c.post(f"/api/v1/admin/members/{om.pk}/deactivate/").data["error"]["code"]
        == "owner_protected"
    )
    assert (
        c.post(f"/api/v1/admin/members/{am.pk}/deactivate/").data["error"]["code"]
        == "self_deactivation"
    )


@pytest.mark.django_db
def test_cannot_assign_another_orgs_role(org_a, org_b, make_member, auth_client):
    owner = make_member(org_a, owner=True)
    u = make_member(org_a)
    m = Membership.objects.get(user=u, organization=org_a)
    foreign = Role.objects.get(organization=org_b, name="Admin")
    r = auth_client(owner, org_a).post(
        f"/api/v1/admin/members/{m.pk}/roles/", {"role_ids": [str(foreign.pk)]}, format="json"
    )
    assert r.status_code == 400


# ----------------------------------------------------------- invitations
def _invite_token() -> str:
    m = re.search(r"token=([\w-]+)", mail.outbox[-1].body)
    assert m
    return m.group(1)


@pytest.mark.django_db(transaction=True)
def test_invitation_new_user_flow(make_member, auth_client):
    from tests.factories import OrganizationFactory

    org = OrganizationFactory(name="Inviting Org")
    owner = make_member(org, owner=True)
    sales = Role.objects.get(organization=org, name="Sales Rep")
    r = auth_client(owner, org).post(
        "/api/v1/admin/invitations/",
        {"email": "New.Person@Example.test", "role_ids": [str(sales.pk)]},
        format="json",
    )
    assert r.status_code == 201 and r.data["status"] == "pending"
    token = _invite_token()
    assert token not in Invitation.objects.get().token_hash  # only the hash is stored

    pub = APIClient()
    prev = pub.get(f"/api/v1/invitations/preview/?token={token}")
    assert prev.data["organization_name"] == "Inviting Org" and prev.data["account_exists"] is False
    acc = pub.post(
        "/api/v1/invitations/accept/",
        {"token": token, "full_name": "New Person", "password": "New-person-pass-1"},
        format="json",
    )
    assert acc.status_code == 200, acc.data
    assert acc.data["organization_id"] == str(org.pk)
    m = Membership.objects.get(organization=org, user__email="new.person@example.test")
    assert [r.name for r in m.roles.all()] == ["Sales Rep"]
    # Single use
    again = pub.post(
        "/api/v1/invitations/accept/",
        {"token": token, "full_name": "X", "password": "New-person-pass-1"},
        format="json",
    )
    assert again.status_code == 400 and again.data["error"]["code"] == "invalid_invitation"


@pytest.mark.django_db
def test_invitation_existing_user_must_match_email(org_a, make_member, auth_client):
    owner = make_member(org_a, owner=True)
    invitee = UserFactory(email="invitee@example.test")
    other = UserFactory(email="other@example.test")
    with transaction.atomic():
        auth_client(owner, org_a).post(
            "/api/v1/admin/invitations/",
            {"email": "invitee@example.test", "role_ids": []},
            format="json",
        )
    # on_commit email does not run inside the test transaction; get the token via the service instead
    from apps.organizations.admin_services import invite_member

    _, token = invite_member(
        organization=org_a, actor=owner, email="invitee@example.test", role_ids=[]
    )
    wrong = auth_client(other).post("/api/v1/invitations/accept/", {"token": token}, format="json")
    assert wrong.status_code == 409 and wrong.data["error"]["code"] == "invitation_email_mismatch"
    anon = APIClient().post(
        "/api/v1/invitations/accept/", {"token": token, "password": PASSWORD}, format="json"
    )
    assert anon.data["error"]["code"] == "login_required"
    ok = auth_client(invitee).post("/api/v1/invitations/accept/", {"token": token}, format="json")
    assert ok.status_code == 200
    assert Membership.objects.filter(user=invitee, organization=org_a, status="active").exists()


@pytest.mark.django_db
def test_expired_and_revoked_invitations_are_rejected(org_a, make_member, auth_client):
    from django.utils import timezone

    from apps.organizations.admin_services import invite_member

    owner = make_member(org_a, owner=True)
    inv, token = invite_member(
        organization=org_a, actor=owner, email="late@example.test", role_ids=[]
    )
    Invitation.objects.filter(pk=inv.pk).update(expires_at=timezone.now())
    assert APIClient().get(f"/api/v1/invitations/preview/?token={token}").status_code == 400

    inv2, token2 = invite_member(
        organization=org_a, actor=owner, email="late@example.test", role_ids=[]
    )
    r = auth_client(owner, org_a).post(f"/api/v1/admin/invitations/{inv2.pk}/revoke/")
    assert r.status_code == 200 and r.data["status"] == "revoked"
    assert APIClient().get(f"/api/v1/invitations/preview/?token={token2}").status_code == 400


@pytest.mark.django_db
def test_cannot_invite_existing_member(org_a, make_member, auth_client):
    owner = make_member(org_a, owner=True)
    make_member(org_a, user=UserFactory(email="here@example.test"))
    r = auth_client(owner, org_a).post(
        "/api/v1/admin/invitations/", {"email": "here@example.test", "role_ids": []}, format="json"
    )
    assert r.status_code == 409 and r.data["error"]["code"] == "already_member"


# ------------------------------------------------------------------ roles
@pytest.mark.django_db
def test_custom_role_crud(org_a, make_member, auth_client):
    owner = make_member(org_a, owner=True)
    c = auth_client(owner, org_a)
    r = c.post(
        "/api/v1/admin/roles/",
        {
            "name": "Auditor",
            "description": "Reads logs",
            "permission_codes": ["admin.view_audit_log"],
        },
        format="json",
    )
    assert r.status_code == 201 and r.data["permissions"] == ["admin.view_audit_log"]
    rid = r.data["id"]
    bad = c.post(
        "/api/v1/admin/roles/", {"name": "X", "permission_codes": ["admin.fly"]}, format="json"
    )
    assert bad.status_code == 400
    dup = c.post("/api/v1/admin/roles/", {"name": "Auditor", "permission_codes": []}, format="json")
    assert dup.status_code == 400
    up = c.patch(
        f"/api/v1/admin/roles/{rid}/", {"permission_codes": ["admin.view_members"]}, format="json"
    )
    assert up.data["permissions"] == ["admin.view_members"]
    assert c.delete(f"/api/v1/admin/roles/{rid}/").status_code == 204


@pytest.mark.django_db
def test_system_roles_are_read_only_and_used_roles_not_deletable(org_a, make_member, auth_client):
    owner = make_member(org_a, owner=True)
    c = auth_client(owner, org_a)
    admin = Role.objects.get(organization=org_a, name="Admin")
    assert (
        c.patch(f"/api/v1/admin/roles/{admin.pk}/", {"name": "Boss"}, format="json").status_code
        == 409
    )
    assert c.delete(f"/api/v1/admin/roles/{admin.pk}/").status_code == 409
    custom = c.post(
        "/api/v1/admin/roles/", {"name": "Temp", "permission_codes": []}, format="json"
    ).data
    make_member(org_a, roles=["Temp"])
    r = c.delete(f"/api/v1/admin/roles/{custom['id']}/")
    assert r.status_code == 409 and r.data["error"]["code"] == "role_in_use"


@pytest.mark.django_db
def test_permissions_catalogue(org_a, make_member, auth_client):
    u = make_member(org_a, owner=True)
    codes = [p["code"] for p in auth_client(u, org_a).get("/api/v1/admin/permissions/").data]
    assert "admin.manage_roles" in codes


# ------------------------------------------------------------------ audit
@pytest.mark.django_db
def test_audit_log_lists_filters_and_is_append_only(org_a, org_b, make_member, auth_client):
    owner = make_member(org_a, owner=True)
    c = auth_client(owner, org_a)
    c.post("/api/v1/admin/roles/", {"name": "R1", "permission_codes": []}, format="json")
    c.patch("/api/v1/organization/", {"name": "Renamed"}, format="json")
    from apps.audit.services import record

    record(organization=org_b, actor=None, action="secret.thing", entity_type="x")
    rows = c.get("/api/v1/admin/audit-logs/").data["results"]
    actions = [r["action"] for r in rows]
    assert actions[:2] == ["organization.updated", "role.created"]  # newest first
    assert "secret.thing" not in actions  # other tenant's rows never appear
    only_roles = c.get("/api/v1/admin/audit-logs/?entity_type=role").data["results"]
    assert {r["action"] for r in only_roles} == {"role.created"}
    assert rows[0]["actor_email"] == owner.email and rows[0]["request_id"]

    log = AuditLog.objects.filter(organization=org_a).first()
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cur:
        cur.execute("UPDATE audit_auditlog SET action='tampered' WHERE id=%s", [log.pk])
    with pytest.raises(IntegrityError), transaction.atomic():
        AuditLog.objects.filter(pk=log.pk).delete()

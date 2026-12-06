from __future__ import annotations

import pytest

from apps.automation.models import OutboxEvent
from apps.crm import services
from apps.crm.models import Contact, Customer, Lead, Opportunity
from apps.organizations.models import Membership
from apps.organizations.rbac import effective_permissions
from tests.factories import OrganizationFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return OrganizationFactory()


@pytest.fixture
def owner(org, make_member):
    return make_member(org, owner=True)


def test_customer_codes_are_sequential_per_org(org, owner):
    a = services.save_customer(organization=org, actor=owner, data={"name": "Alpha"})
    b = services.save_customer(organization=org, actor=owner, data={"name": "Beta"})
    other = services.save_customer(
        organization=OrganizationFactory(), actor=owner, data={"name": "X"}
    )
    assert (a.code, b.code, other.code) == ("CUST-00001", "CUST-00002", "CUST-00001")


def test_lead_conversion_creates_customer_contact_and_opportunity(org, owner):
    lead = services.save_lead(
        organization=org,
        actor=owner,
        data={
            "title": "50 chairs",
            "company_name": "Karachi Office Co",
            "contact_name": "Ayesha Khan",
            "email": "ayesha@example.test",
            "estimated_value": "120000",
        },
    )
    customer, opp = services.convert_lead(organization=org, actor=owner, lead_id=lead.pk)
    lead.refresh_from_db()
    assert lead.status == "converted" and lead.converted_customer == customer
    assert customer.name == "Karachi Office Co" and customer.customer_type == "company"
    c = Contact.objects.get(customer=customer)
    assert (c.first_name, c.last_name, c.is_primary) == ("Ayesha", "Khan", True)
    assert opp is not None and opp.expected_value == 120000 and opp.lead == lead
    assert OutboxEvent.objects.filter(event_type="crm.lead_converted").count() == 1
    with pytest.raises(services.BusinessRuleViolation):
        services.convert_lead(organization=org, actor=owner, lead_id=lead.pk)
    with pytest.raises(services.BusinessRuleViolation):
        services.save_lead(organization=org, actor=owner, data={"title": "edit"}, lead=lead)


def test_lead_status_transitions(org, owner):
    lead = services.save_lead(organization=org, actor=owner, data={"title": "T"})
    services.save_lead(organization=org, actor=owner, data={"status": "qualified"}, lead=lead)
    with pytest.raises(services.BusinessRuleViolation):
        services.save_lead(organization=org, actor=owner, data={"status": "new"}, lead=lead)
    with pytest.raises(services.BusinessRuleViolation):
        services.save_lead(organization=org, actor=owner, data={"status": "converted"}, lead=lead)
    services.save_lead(organization=org, actor=owner, data={"status": "lost"}, lead=lead)
    with pytest.raises(services.BusinessRuleViolation):
        services.convert_lead(organization=org, actor=owner, lead_id=lead.pk)


def test_opportunity_close_is_final(org, owner):
    cust = services.save_customer(organization=org, actor=owner, data={"name": "C"})
    opp = services.save_opportunity(
        organization=org, actor=owner, data={"name": "D", "customer": cust}
    )
    with pytest.raises(services.BusinessRuleViolation):
        services.save_opportunity(
            organization=org, actor=owner, data={"stage": "won"}, opportunity=opp
        )
    won = services.close_opportunity(organization=org, actor=owner, opportunity_id=opp.pk, won=True)
    assert won.stage == "won" and won.probability == 100 and won.closed_at
    with pytest.raises(services.BusinessRuleViolation):
        services.close_opportunity(organization=org, actor=owner, opportunity_id=opp.pk, won=False)


def test_only_one_primary_contact(org, owner):
    cust = services.save_customer(organization=org, actor=owner, data={"name": "C"})
    services.save_contact(
        organization=org, actor=owner, customer=cust, data={"first_name": "A", "is_primary": True}
    )
    services.save_contact(
        organization=org, actor=owner, customer=cust, data={"first_name": "B", "is_primary": True}
    )
    assert list(
        Contact.objects.filter(customer=cust, is_primary=True).values_list("first_name", flat=True)
    ) == ["B"]


def test_activity_must_link_to_a_record_in_the_same_org(org, owner):
    foreign = Customer.objects.create(organization=OrganizationFactory(), code="X", name="X")
    with pytest.raises(services.ValidationFailed):
        services.save_activity(
            organization=org,
            actor=owner,
            data={
                "activity_type": "call",
                "subject": "s",
                "related_type": "customer",
                "related_id": foreign.pk,
            },
        )


def test_sales_rep_role_has_crm_but_not_view_all(org, make_member):
    rep = make_member(org, roles=["Sales Rep"])
    perms = effective_permissions(Membership.objects.get(user=rep, organization=org))
    assert {"crm.manage_lead", "crm.convert_lead", "crm.manage_opportunity"} <= perms
    assert "crm.view_all_records" not in perms


# ------------------------------------------------------------------- API + record scope
def test_reps_see_only_their_own_leads_managers_see_all(org, make_member, auth_client):
    rep1 = make_member(org, roles=["Sales Rep"])
    rep2 = make_member(org, roles=["Sales Rep"])
    manager = make_member(org, roles=["Sales Manager"])
    c1, c2 = auth_client(rep1, org), auth_client(rep2, org)
    r = c1.post("/api/v1/crm/leads/", {"title": "Rep1 lead"}, format="json")
    assert r.status_code == 201, r.data
    lead_id = r.data["id"]
    assert r.data["owner"] == rep1.pk
    c2.post("/api/v1/crm/leads/", {"title": "Rep2 lead"}, format="json")
    titles = lambda c: {x["title"] for x in c.get("/api/v1/crm/leads/").data["results"]}  # noqa: E731
    assert titles(c1) == {"Rep1 lead"}
    assert titles(auth_client(manager, org)) == {"Rep1 lead", "Rep2 lead"}
    assert c2.get(f"/api/v1/crm/leads/{lead_id}/").status_code == 404
    assert c2.post(f"/api/v1/crm/leads/{lead_id}/convert/", {}, format="json").status_code == 404
    r = c1.post(f"/api/v1/crm/leads/{lead_id}/convert/", {}, format="json")
    assert r.status_code == 201 and r.data["customer"]["code"] == "CUST-00001"
    assert r.data["opportunity"]["owner"] == rep1.pk


def test_owner_must_be_member_of_the_org(org, owner, auth_client, make_member):
    outsider = make_member(OrganizationFactory())
    r = auth_client(owner, org).post(
        "/api/v1/crm/leads/", {"title": "x", "owner": str(outsider.pk)}, format="json"
    )
    assert r.status_code == 400 and "owner" in r.data["error"]["field_errors"]


def test_customer_360_summary(org, owner, auth_client):
    c = auth_client(owner, org)
    cust = c.post("/api/v1/crm/customers/", {"name": "Lahore Traders"}, format="json").data
    c.post("/api/v1/crm/contacts/", {"customer": cust["id"], "first_name": "Bilal"}, format="json")
    opp = c.post(
        "/api/v1/crm/opportunities/",
        {"name": "Q3 order", "customer": cust["id"], "expected_value": "50000.00"},
        format="json",
    ).data
    c.post(
        "/api/v1/crm/activities/",
        {
            "activity_type": "call",
            "subject": "Intro call",
            "related_type": "customer",
            "related_id": cust["id"],
        },
        format="json",
    )
    s = c.get(f"/api/v1/crm/customers/{cust['id']}/summary/").data
    assert (
        s["open_pipeline"] == {"count": 1, "value": "50000.00"}
        or str(s["open_pipeline"]["value"]) == "50000.00"
    )
    assert len(s["contacts"]) == 1 and len(s["activities"]) == 1
    r = c.post(
        f"/api/v1/crm/opportunities/{opp['id']}/mark-lost/", {"reason": "Price"}, format="json"
    )
    assert r.data["stage"] == "lost" and r.data["lost_reason"] == "Price"
    assert c.post(f"/api/v1/crm/customers/{cust['id']}/archive/").data["is_active"] is False
    assert c.get("/api/v1/crm/customers/").data["count"] == 0
    assert Opportunity.objects.count() == 1 and Lead.objects.count() == 0


def test_viewer_cannot_create_customers(org, make_member, auth_client):
    viewer = make_member(org, roles=["Viewer"])
    c = auth_client(viewer, org)
    assert c.get("/api/v1/crm/customers/").status_code == 200
    assert c.post("/api/v1/crm/customers/", {"name": "x"}, format="json").status_code == 403

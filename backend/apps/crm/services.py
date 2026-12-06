"""CRM services: customers, leads (with conversion), opportunities, activities."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit.services import diff, record
from apps.automation.services import emit_event
from apps.core.exceptions import BusinessRuleViolation, NotFound, ValidationFailed
from apps.organizations.services import next_code

from .models import (
    OPEN_STAGES,
    Activity,
    Contact,
    Customer,
    Lead,
    LeadStatus,
    Opportunity,
    OpportunityStage,
    RelatedType,
)

if TYPE_CHECKING:
    from apps.accounts.models import User
    from apps.organizations.models import Organization


def _audit(
    org: Organization, actor: User, action: str, obj: Any, changes: dict[str, Any] | None = None
) -> None:
    record(
        organization=org,
        actor=actor,
        action=f"crm.{action}",
        entity_type=obj._meta.model_name,
        entity_id=obj.pk,
        entity_label=str(obj),
        changes=changes or {},
    )


def _save(
    obj: Any,
    org: Organization,
    actor: User,
    data: dict[str, Any],
    created_action: str,
    updated_action: str,
    unique_field: str | None = None,
) -> Any:
    is_new = obj._state.adding
    before = {} if is_new else {k: str(getattr(obj, k)) for k in data}
    for k, v in data.items():
        setattr(obj, k, v)
    if is_new:
        obj.organization = org
        obj.created_by = actor
    obj.updated_by = actor
    try:
        with transaction.atomic():
            obj.save()
    except IntegrityError as exc:
        if unique_field:
            raise ValidationFailed(
                field_errors={unique_field: ["This value is already used."]}
            ) from exc
        raise
    _audit(
        org,
        actor,
        created_action if is_new else updated_action,
        obj,
        {} if is_new else diff(before, {k: str(getattr(obj, k)) for k in data}),
    )
    return obj


# ----------------------------------------------------------------- customers
@transaction.atomic
def save_customer(
    *,
    organization: Organization,
    actor: User,
    data: dict[str, Any],
    customer: Customer | None = None,
) -> Customer:
    obj = customer or Customer()
    if obj._state.adding and not data.get("code"):
        data = {
            **data,
            "code": next_code(organization=organization, doc_type="customer", prefix="CUST"),
        }
    return _save(
        obj, organization, actor, data, "customer_created", "customer_updated", unique_field="code"
    )


@transaction.atomic
def save_contact(
    *,
    organization: Organization,
    actor: User,
    customer: Customer,
    data: dict[str, Any],
    contact: Contact | None = None,
) -> Contact:
    obj = contact or Contact(customer=customer)
    if data.get("is_primary"):
        Contact.objects.filter(customer=customer, is_primary=True).exclude(pk=obj.pk).update(
            is_primary=False
        )
    return _save(obj, organization, actor, data, "contact_created", "contact_updated")


# ----------------------------------------------------------------- leads
LEAD_TRANSITIONS = {
    LeadStatus.NEW: {LeadStatus.CONTACTED, LeadStatus.QUALIFIED, LeadStatus.LOST},
    LeadStatus.CONTACTED: {LeadStatus.QUALIFIED, LeadStatus.LOST, LeadStatus.NEW},
    LeadStatus.QUALIFIED: {LeadStatus.CONTACTED, LeadStatus.LOST},
    LeadStatus.LOST: {LeadStatus.NEW},
    LeadStatus.CONVERTED: set(),
}


@transaction.atomic
def save_lead(
    *, organization: Organization, actor: User, data: dict[str, Any], lead: Lead | None = None
) -> Lead:
    obj = lead or Lead(owner=actor)
    if lead is not None and lead.status == LeadStatus.CONVERTED:
        raise BusinessRuleViolation(
            "Converted leads are read-only.", code="invalid_state_transition"
        )
    new_status = data.get("status")
    if new_status == LeadStatus.CONVERTED:
        raise BusinessRuleViolation(
            "Use the convert action to convert a lead.", code="invalid_state_transition"
        )
    if (
        lead is not None
        and new_status
        and new_status != lead.status
        and new_status not in LEAD_TRANSITIONS[LeadStatus(lead.status)]
    ):
        raise BusinessRuleViolation(
            f"A lead can't move from {lead.status} to {new_status}.",
            code="invalid_state_transition",
        )
    return _save(obj, organization, actor, data, "lead_created", "lead_updated")


@transaction.atomic
def convert_lead(
    *,
    organization: Organization,
    actor: User,
    lead_id: Any,
    create_opportunity: bool = True,
    opportunity_name: str = "",
) -> tuple[Customer, Opportunity | None]:
    lead = Lead.objects.select_for_update().filter(organization=organization, pk=lead_id).first()
    if lead is None:
        raise NotFound("Lead not found.")
    if lead.status in (LeadStatus.CONVERTED, LeadStatus.LOST):
        raise BusinessRuleViolation(
            f"A {lead.status} lead can't be converted.", code="invalid_state_transition"
        )
    name = lead.company_name or lead.contact_name or lead.title
    customer = save_customer(
        organization=organization,
        actor=actor,
        data={
            "name": name,
            "email": lead.email,
            "phone": lead.phone,
            "customer_type": "company" if lead.company_name else "individual",
            "owner": lead.owner,
        },
    )
    if lead.contact_name:
        first, _, last = lead.contact_name.partition(" ")
        save_contact(
            organization=organization,
            actor=actor,
            customer=customer,
            data={
                "first_name": first,
                "last_name": last,
                "email": lead.email,
                "phone": lead.phone,
                "is_primary": True,
            },
        )
    opp = None
    if create_opportunity:
        opp = save_opportunity(
            organization=organization,
            actor=actor,
            data={
                "name": opportunity_name or lead.title,
                "customer": customer,
                "lead": lead,
                "expected_value": lead.estimated_value,
                "owner": lead.owner,
            },
        )
    lead.status = LeadStatus.CONVERTED
    lead.converted_customer = customer
    lead.converted_at = timezone.now()
    lead.updated_by = actor
    lead.save(
        update_fields=["status", "converted_customer", "converted_at", "updated_by", "updated_at"]
    )
    _audit(
        organization,
        actor,
        "lead_converted",
        lead,
        {"customer": customer.code, "opportunity": opp.name if opp else None},
    )
    emit_event(
        organization=organization,
        event_type="crm.lead_converted",
        payload={
            "lead_id": lead.pk,
            "customer_id": customer.pk,
            "opportunity_id": opp.pk if opp else None,
        },
    )
    return customer, opp


# ----------------------------------------------------------------- opportunities
@transaction.atomic
def save_opportunity(
    *,
    organization: Organization,
    actor: User,
    data: dict[str, Any],
    opportunity: Opportunity | None = None,
) -> Opportunity:
    if opportunity is not None and opportunity.stage not in OPEN_STAGES:
        raise BusinessRuleViolation(
            "Closed opportunities are read-only. Reopen is not supported in v1.",
            code="invalid_state_transition",
        )
    if data.get("stage") in (OpportunityStage.WON, OpportunityStage.LOST):
        raise BusinessRuleViolation(
            "Use mark-won or mark-lost to close an opportunity.", code="invalid_state_transition"
        )
    obj = opportunity or Opportunity(owner=actor)
    return _save(obj, organization, actor, data, "opportunity_created", "opportunity_updated")


@transaction.atomic
def close_opportunity(
    *, organization: Organization, actor: User, opportunity_id: Any, won: bool, reason: str = ""
) -> Opportunity:
    opp = (
        Opportunity.objects.select_for_update()
        .filter(organization=organization, pk=opportunity_id)
        .first()
    )
    if opp is None:
        raise NotFound("Opportunity not found.")
    if opp.stage not in OPEN_STAGES:
        raise BusinessRuleViolation(
            "This opportunity is already closed.", code="invalid_state_transition"
        )
    old = opp.stage
    opp.stage = OpportunityStage.WON if won else OpportunityStage.LOST
    opp.probability = 100 if won else 0
    opp.lost_reason = "" if won else reason
    opp.closed_at = timezone.now()
    opp.updated_by = actor
    opp.save()
    _audit(
        organization,
        actor,
        "opportunity_won" if won else "opportunity_lost",
        opp,
        {"stage": {"from": old, "to": opp.stage}},
    )
    emit_event(
        organization=organization,
        event_type=f"crm.opportunity_{'won' if won else 'lost'}",
        payload={
            "opportunity_id": opp.pk,
            "customer_id": opp.customer_id,
            "value": opp.expected_value,
        },
    )
    return opp


# ----------------------------------------------------------------- activities
RELATED_MODELS = {
    RelatedType.CUSTOMER: Customer,
    RelatedType.LEAD: Lead,
    RelatedType.OPPORTUNITY: Opportunity,
}


@transaction.atomic
def save_activity(
    *,
    organization: Organization,
    actor: User,
    data: dict[str, Any],
    activity: Activity | None = None,
) -> Activity:
    rtype = data.get("related_type", activity.related_type if activity else None)
    rid = data.get("related_id", activity.related_id if activity else None)
    model = RELATED_MODELS.get(RelatedType(rtype)) if rtype in RelatedType.values else None
    if model is None or not model.objects.filter(organization=organization, pk=rid).exists():
        raise ValidationFailed(field_errors={"related_id": ["The linked record was not found."]})
    obj = activity or Activity(owner=actor)
    return _save(obj, organization, actor, data, "activity_created", "activity_updated")

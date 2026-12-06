from __future__ import annotations

from django.conf import settings
from django.db import models

from apps.core.money import MONEY_DECIMALS, MONEY_MAX_DIGITS
from apps.organizations.tenancy import TenantModel


class CustomerType(models.TextChoices):
    COMPANY = "company", "Company"
    INDIVIDUAL = "individual", "Individual"


class Customer(TenantModel):
    code = models.CharField(max_length=30)
    customer_type = models.CharField(
        max_length=20, choices=CustomerType.choices, default=CustomerType.COMPANY
    )
    name = models.CharField(max_length=255)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    tax_id = models.CharField(max_length=100, blank=True)
    billing_address = models.TextField(blank=True)
    shipping_address = models.TextField(blank=True)
    payment_terms_days = models.PositiveSmallIntegerField(default=0)
    credit_limit = models.DecimalField(
        max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMALS, default=0
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"], name="customer_org_code_uniq"),
            models.CheckConstraint(
                condition=models.Q(customer_type__in=CustomerType.values),
                name="customer_type_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(credit_limit__gte=0), name="customer_credit_ge_0"
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "is_active", "name"], name="customer_org_active_idx"
            )
        ]

    def __str__(self) -> str:
        return self.name


class Contact(TenantModel):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="contacts")
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    job_title = models.CharField(max_length=100, blank=True)
    is_primary = models.BooleanField(default=False)

    class Meta:
        ordering = ["-is_primary", "first_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["customer"], condition=models.Q(is_primary=True), name="contact_one_primary"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()


class LeadStatus(models.TextChoices):
    NEW = "new", "New"
    CONTACTED = "contacted", "Contacted"
    QUALIFIED = "qualified", "Qualified"
    CONVERTED = "converted", "Converted"
    LOST = "lost", "Lost"


class Lead(TenantModel):
    title = models.CharField(max_length=255)
    company_name = models.CharField(max_length=255, blank=True)
    contact_name = models.CharField(max_length=255, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    source = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=20, choices=LeadStatus.choices, default=LeadStatus.NEW)
    estimated_value = models.DecimalField(
        max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMALS, default=0
    )
    notes = models.TextField(blank=True)
    lost_reason = models.CharField(max_length=255, blank=True)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    converted_customer = models.ForeignKey(
        Customer, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    converted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=LeadStatus.values), name="lead_status_valid"
            ),
            models.CheckConstraint(
                condition=~models.Q(status="converted")
                | models.Q(converted_customer__isnull=False),
                name="lead_converted_has_customer",
            ),
        ]
        indexes = [models.Index(fields=["organization", "status"], name="lead_org_status_idx")]

    def __str__(self) -> str:
        return self.title


class OpportunityStage(models.TextChoices):
    PROSPECTING = "prospecting", "Prospecting"
    PROPOSAL = "proposal", "Proposal"
    NEGOTIATION = "negotiation", "Negotiation"
    WON = "won", "Won"
    LOST = "lost", "Lost"


OPEN_STAGES = {
    OpportunityStage.PROSPECTING,
    OpportunityStage.PROPOSAL,
    OpportunityStage.NEGOTIATION,
}


class Opportunity(TenantModel):
    name = models.CharField(max_length=255)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="opportunities")
    lead = models.ForeignKey(
        Lead, null=True, blank=True, on_delete=models.SET_NULL, related_name="opportunities"
    )
    stage = models.CharField(
        max_length=20, choices=OpportunityStage.choices, default=OpportunityStage.PROSPECTING
    )
    expected_value = models.DecimalField(
        max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMALS, default=0
    )
    probability = models.PositiveSmallIntegerField(default=10)
    expected_close_date = models.DateField(null=True, blank=True)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    closed_at = models.DateTimeField(null=True, blank=True)
    lost_reason = models.CharField(max_length=255, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["expected_close_date", "name"]
        verbose_name_plural = "opportunities"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(stage__in=OpportunityStage.values), name="opp_stage_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(probability__lte=100), name="opp_probability_0_100"
            ),
            models.CheckConstraint(
                condition=models.Q(expected_value__gte=0), name="opp_value_ge_0"
            ),
        ]
        indexes = [models.Index(fields=["organization", "stage"], name="opp_org_stage_idx")]

    def __str__(self) -> str:
        return self.name


class ActivityType(models.TextChoices):
    CALL = "call", "Call"
    EMAIL = "email", "Email"
    MEETING = "meeting", "Meeting"
    NOTE = "note", "Note"
    TASK = "task", "Task"


class RelatedType(models.TextChoices):
    CUSTOMER = "customer", "Customer"
    LEAD = "lead", "Lead"
    OPPORTUNITY = "opportunity", "Opportunity"


class Activity(TenantModel):
    """Typed reference (related_type + related_id) instead of GenericForeignKey: explicit queries."""

    activity_type = models.CharField(max_length=20, choices=ActivityType.choices)
    subject = models.CharField(max_length=255)
    body = models.TextField(blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    is_done = models.BooleanField(default=False)
    related_type = models.CharField(max_length=20, choices=RelatedType.choices)
    related_id = models.UUIDField()
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["is_done", "due_at", "-created_at"]
        verbose_name_plural = "activities"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(activity_type__in=ActivityType.values),
                name="activity_type_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(related_type__in=RelatedType.values),
                name="activity_related_valid",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "related_type", "related_id"], name="activity_related_idx"
            )
        ]

    def __str__(self) -> str:
        return self.subject

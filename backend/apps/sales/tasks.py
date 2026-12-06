"""Scheduled sales jobs (Celery beat, see config/settings/base.py)."""

from __future__ import annotations

from celery import shared_task

from apps.organizations.models import Organization
from apps.organizations.services import local_today

from . import services


@shared_task(name="finance.emit_overdue_invoice_events")
def emit_overdue_invoice_events() -> int:
    """Daily: one ``finance.invoice_overdue`` event per invoice per reminder stage.
    Lives in sales (it reads invoices) but keeps the documented task name."""
    total = 0
    for org in Organization.objects.filter(status=Organization.Status.ACTIVE):
        total += services.emit_overdue_invoice_events(organization=org, today=local_today(org))
    return total


@shared_task(name="sales.expire_quotations")
def expire_quotations() -> int:
    """Daily: mark sent quotations past their valid-until date as expired."""
    total = 0
    for org in Organization.objects.filter(status=Organization.Status.ACTIVE):
        total += services.expire_quotations(organization=org, today=local_today(org))
    return total

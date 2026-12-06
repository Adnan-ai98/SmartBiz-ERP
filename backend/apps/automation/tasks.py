"""Celery tasks for webhook delivery (schedule in config/settings/base.py)."""

from __future__ import annotations

from celery import shared_task

from . import services


@shared_task(name="automation.dispatch_outbox")
def dispatch_outbox() -> int:
    """Every 10 s (and right after commits): pending events -> deliveries -> send."""
    ids = services.dispatch_outbox()
    for delivery_id in ids:
        deliver_webhook.delay(delivery_id)
    return len(ids)


@shared_task(name="automation.deliver_webhook")
def deliver_webhook(delivery_id: str) -> str | None:
    d = services.deliver(delivery_id)
    return d.status if d else None


@shared_task(name="automation.retry_due_deliveries")
def retry_due_deliveries() -> int:
    """Every 30 s: send deliveries whose backoff has elapsed."""
    ids = services.due_deliveries()
    for delivery_id in ids:
        deliver_webhook.delay(delivery_id)
    return len(ids)

"""Hourly: emit ``reports.daily_summary_ready`` at 08:00 organization time."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from apps.automation.models import OutboxEvent
from apps.automation.services import emit_event
from apps.organizations.models import Organization

SUMMARY_HOUR = 8


def emit_daily_summary_if_due(org: Organization, now: dt.datetime) -> bool:
    local = now.astimezone(ZoneInfo(org.timezone))
    if local.hour != SUMMARY_HOUR:
        return False
    day = (local.date() - dt.timedelta(days=1)).isoformat()
    with transaction.atomic():
        if OutboxEvent.objects.filter(
            organization=org, event_type="reports.daily_summary_ready", payload__date=day
        ).exists():
            return False
        emit_event(
            organization=org,
            event_type="reports.daily_summary_ready",
            payload={
                "date": day,
                "fetch": f"/api/v1/integrations/n8n/reports/daily-summary/?date={day}",
            },
        )
    return True


@shared_task(name="reports.emit_daily_summaries")
def emit_daily_summaries() -> int:
    now = timezone.now()
    return sum(
        emit_daily_summary_if_due(org, now)
        for org in Organization.objects.filter(status=Organization.Status.ACTIVE)
    )

from __future__ import annotations

from celery import shared_task

from . import services


@shared_task(name="reports.run_export")
def run_export(export_id: str) -> str:
    return str(services.run_export_now(export_id).status)


@shared_task(name="reports.purge_old_exports")
def purge_old_exports() -> int:
    return services.purge_old_exports()

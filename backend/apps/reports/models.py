"""Background report exports (RPT-05) and the organization data export (ADM-11)."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.organizations.tenancy import TenantModel


class ExportStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    RUNNING = "running", "Running"
    DONE = "done", "Done"
    FAILED = "failed", "Failed"


def export_path(instance: ReportExport, filename: str) -> str:
    return f"exports/{instance.organization_id}/{instance.pk}/{filename}"


class ReportExport(TenantModel):
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+"
    )
    report_key = models.CharField(max_length=60)
    params = models.JSONField(default=dict, blank=True)
    format = models.CharField(max_length=10, default="csv")
    status = models.CharField(
        max_length=20, choices=ExportStatus.choices, default=ExportStatus.PENDING
    )
    file = models.FileField(upload_to=export_path, blank=True, max_length=300)
    filename = models.CharField(max_length=200, blank=True)
    row_count = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=500, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=ExportStatus.values), name="export_status_valid"
            ),
        ]
        indexes = [models.Index(fields=["organization", "requested_by", "-created_at"])]

    def __str__(self) -> str:
        return f"{self.report_key} ({self.status})"

"""CSV rendering, background exports and the organization data export."""

from __future__ import annotations

import csv
import datetime as dt
import io
import zipfile
from collections.abc import Iterable
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.apps import apps as django_apps
from django.conf import settings
from django.core import signing
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from apps.audit.services import record
from apps.core.exceptions import NotFound, PermissionDenied, ValidationFailed

from .models import ExportStatus, ReportExport
from .registry import REPORTS, ReportResult, resolve_params, run_report

if TYPE_CHECKING:
    from apps.accounts.models import User
    from apps.organizations.models import Membership, Organization

ORG_EXPORT_KEY = "organization_data"
_SIGNER_SALT = "reports.export-download"
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
# Columns never written to the organization export (secrets and credential material).
_SECRET_MARKERS = ("secret", "hash", "token", "password", "encrypted", "signing")


def _cell(value: Any) -> Any:
    """CSV-safe value. Text starting with a formula character is prefixed with a
    quote so spreadsheets show it instead of running it (CSV injection)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (Decimal, int, float)):
        return str(value)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    text = str(value)
    if text.startswith(_FORMULA_START):
        return "'" + text
    return text


def render_csv(result: ReportResult) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([c.label for c in result.columns])
    for row in result.rows:
        w.writerow([_cell(row.get(c.key)) for c in result.columns])
    if result.totals:
        keys = [c.key for c in result.columns]
        w.writerow(["Total", *[_cell(result.totals.get(k, "")) for k in keys[1:]]])
    return buf.getvalue()


# ------------------------------------------------------------------ background exports
def start_export(
    *,
    organization: Organization,
    actor: User,
    membership: Membership,
    permissions: Iterable[str],
    report_key: str,
    params: dict[str, Any],
) -> ReportExport:
    if report_key == ORG_EXPORT_KEY:
        if not membership.is_owner:
            raise PermissionDenied("Only the organization owner can export all its data.")
        fmt, clean = "zip", {}
    else:
        report = REPORTS.get(report_key)
        if report is None:
            raise ValidationFailed(field_errors={"report_key": ["Unknown report."]})
        if not report.allowed(permissions):
            raise PermissionDenied("You can't view this report.")
        fmt = "csv"
        clean = {k: str(v) for k, v in resolve_params(organization, report, params).items()}
    with transaction.atomic():
        export = ReportExport.objects.create(
            organization=organization,
            requested_by=actor,
            created_by=actor,
            report_key=report_key,
            params=clean,
            format=fmt,
        )
        record(
            organization=organization,
            actor=actor,
            action="reports.export_requested",
            entity_type="reportexport",
            entity_id=export.pk,
            entity_label=report_key,
            changes={"params": clean},
        )
        transaction.on_commit(lambda: _enqueue(export.pk))
    return export


def _enqueue(export_id: Any) -> None:
    from .tasks import run_export

    if getattr(settings, "CELERY_TASK_ALWAYS_EAGER", False):
        run_export(str(export_id))
        return
    try:
        run_export.delay(str(export_id))
    except Exception:  # broker down: run it here so the user still gets the file
        run_export(str(export_id))


def run_export_now(export_id: Any) -> ReportExport:
    """Build the file. Safe to call twice: a finished export is left alone."""
    with transaction.atomic():
        export = (
            ReportExport.objects.select_for_update()
            .select_related("organization")
            .get(pk=export_id)
        )
        if export.status in (ExportStatus.DONE, ExportStatus.RUNNING):
            return export
        export.status, export.started_at = ExportStatus.RUNNING, timezone.now()
        export.save(update_fields=["status", "started_at", "updated_at"])
    org = export.organization
    stamp = timezone.localdate().isoformat()
    try:
        if export.report_key == ORG_EXPORT_KEY:
            content, rows = organization_archive(org)
            name = f"{org.slug or 'organization'}-data-{stamp}.zip"
        else:
            result = run_report(org, export.report_key, export.params)
            content, rows = render_csv(result).encode("utf-8-sig"), len(result.rows)
            name = f"{export.report_key.replace('_', '-')}-{stamp}.csv"
        export.file.save(name, ContentFile(content), save=False)
        export.filename, export.row_count = name, rows
        export.status = ExportStatus.DONE
    except Exception as exc:  # recorded for the user; the worker log has the traceback
        export.status, export.error = ExportStatus.FAILED, str(exc)[:500]
    export.finished_at = timezone.now()
    export.save()
    return export


def download_token(export: ReportExport) -> str:
    return signing.TimestampSigner(salt=_SIGNER_SALT).sign_object(
        {"e": str(export.pk), "u": str(export.requested_by_id)}
    )


def export_from_token(token: str) -> ReportExport:
    max_age = int(getattr(settings, "REPORT_EXPORT_LINK_MAX_AGE", 900))
    try:
        data = signing.TimestampSigner(salt=_SIGNER_SALT).unsign_object(token, max_age=max_age)
    except signing.BadSignature as exc:  # includes SignatureExpired
        raise NotFound("This download link is invalid or has expired.") from exc
    export = ReportExport.objects.filter(
        pk=data["e"], requested_by_id=data["u"], status=ExportStatus.DONE
    ).first()
    if export is None or not export.file:
        raise NotFound("This download link is invalid or has expired.")
    return export


def purge_old_exports(now: dt.datetime | None = None) -> int:
    keep = int(getattr(settings, "REPORT_EXPORT_KEEP_DAYS", 7))
    cutoff = (now or timezone.now()) - dt.timedelta(days=keep)
    old = ReportExport.objects.filter(created_at__lt=cutoff)
    n = 0
    for e in old:
        if e.file:
            e.file.delete(save=False)
        e.delete()
        n += 1
    return n


# ------------------------------------------------------------------ ADM-11
def _tenant_models() -> list[Any]:
    out = []
    for model in django_apps.get_models():
        names = {f.name for f in model._meta.get_fields()}
        if "organization" in names and model is not ReportExport and not model._meta.proxy:
            out.append(model)
    return sorted(out, key=lambda m: m._meta.label)


def _safe_fields(model: Any) -> list[Any]:
    return [
        f
        for f in model._meta.concrete_fields
        if not any(m in f.name.lower() for m in _SECRET_MARKERS)
    ]


def organization_archive(organization: Organization) -> tuple[bytes, int]:
    """One CSV per table with this organization's rows, plus a manifest.
    Secrets (webhook secrets, key hashes, tokens) are left out on purpose."""
    buf = io.BytesIO()
    total = 0
    manifest = ["table,rows"]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        org_fields = _safe_fields(type(organization))
        zf.writestr(
            "organization.csv",
            _rows_csv(org_fields, [organization]),
        )
        for model in _tenant_models():
            fields = _safe_fields(model)
            qs = model._base_manager.filter(organization=organization).order_by("pk")
            rows = list(qs.iterator(chunk_size=2000))
            if not rows:
                continue
            name = f"{model._meta.app_label}/{model._meta.model_name}.csv"
            zf.writestr(name, _rows_csv(fields, rows))
            manifest.append(f"{name},{len(rows)}")
            total += len(rows)
        zf.writestr(
            "README.txt",
            "SmartBiz ERP organization export\n"
            f"Organization: {organization.name}\nCreated: {timezone.now().isoformat()}\n"
            "One CSV per table. Ids are UUIDs; *_id columns point at other tables.\n"
            "Secrets (webhook secrets, API key hashes, tokens) are not included.\n",
        )
        zf.writestr("manifest.csv", "\n".join(manifest) + "\n")
    return buf.getvalue(), total


def _rows_csv(fields: list[Any], rows: list[Any]) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow([f.attname for f in fields])
    for r in rows:
        w.writerow([_cell(getattr(r, f.attname)) for f in fields])
    return out.getvalue()

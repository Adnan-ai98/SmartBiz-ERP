"""Reports reuse each module's own view permissions (RPT-02); see ``registry``.

``reports.view_daily_summary`` is registered by the integrations app, which
needed it first (Phase 6)."""

from apps.organizations.permissions import register

EXPORT_DATA = "reports.export_data"  # start background exports of reports you can view

register("reports", {EXPORT_DATA: "Export reports to CSV in the background"})

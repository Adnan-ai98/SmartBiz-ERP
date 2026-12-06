from apps.organizations.permissions import register

# The reports module arrives in Phase 7; the daily summary it will own is needed
# now by the n8n daily-report workflow, so its permission is registered here.
VIEW_DAILY_SUMMARY = "reports.view_daily_summary"

register("reports", {VIEW_DAILY_SUMMARY: "View the daily business summary"})

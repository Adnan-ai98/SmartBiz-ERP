from apps.organizations.permissions import register

VIEW_CUSTOMER = "crm.view_customer"
MANAGE_CUSTOMER = "crm.manage_customer"
VIEW_LEAD = "crm.view_lead"
MANAGE_LEAD = "crm.manage_lead"
CONVERT_LEAD = "crm.convert_lead"
VIEW_OPPORTUNITY = "crm.view_opportunity"
MANAGE_OPPORTUNITY = "crm.manage_opportunity"
VIEW_ACTIVITY = "crm.view_activity"
MANAGE_ACTIVITY = "crm.manage_activity"
# Without this, lead/opportunity/activity lists show only the user's own records.
VIEW_ALL_RECORDS = "crm.view_all_records"

register(
    "crm",
    {
        VIEW_CUSTOMER: "View customers and contacts",
        MANAGE_CUSTOMER: "Create and edit customers and contacts",
        VIEW_LEAD: "View leads",
        MANAGE_LEAD: "Create and edit leads",
        CONVERT_LEAD: "Convert leads into customers",
        VIEW_OPPORTUNITY: "View opportunities",
        MANAGE_OPPORTUNITY: "Create, edit, win or lose opportunities",
        VIEW_ACTIVITY: "View activities",
        MANAGE_ACTIVITY: "Create and edit activities",
        VIEW_ALL_RECORDS: "See every user's leads, opportunities and activities (not only own)",
    },
)

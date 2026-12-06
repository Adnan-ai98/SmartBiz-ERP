from apps.organizations.permissions import register

MANAGE_WEBHOOKS = "automation.manage_webhooks"
VIEW_LOGS = "automation.view_logs"
MANAGE_API_KEYS = "automation.manage_api_keys"
WRITE_CALLBACKS = "automation.write_callbacks"  # for API keys: n8n reports workflow results

register(
    "automation",
    {
        MANAGE_WEBHOOKS: "Manage webhook subscriptions (n8n)",
        VIEW_LOGS: "View the event, delivery and inbound logs",
        MANAGE_API_KEYS: "Create and revoke API keys for integrations",
        WRITE_CALLBACKS: "Report workflow results back to SmartBiz (API keys)",
    },
)

from apps.organizations.permissions import register

USE_ASSISTANT = "ai.use_assistant"
VIEW_USAGE = "ai.view_usage"

register(
    "ai",
    {
        USE_ASSISTANT: "Use the AI assistant (answers only with data you may see)",
        VIEW_USAGE: "View AI usage, conversations' tool calls and token counts",
    },
)

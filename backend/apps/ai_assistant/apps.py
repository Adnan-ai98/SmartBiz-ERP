from django.apps import AppConfig


class AiAssistantConfig(AppConfig):
    name = "apps.ai_assistant"
    label = "ai_assistant"
    verbose_name = "AI assistant"

    def ready(self) -> None:
        from . import permissions  # noqa: F401  (registers permission codes)

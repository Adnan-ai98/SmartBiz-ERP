from django.apps import AppConfig


class AutomationConfig(AppConfig):
    name = "apps.automation"
    label = "automation"
    verbose_name = "Automation"

    def ready(self) -> None:
        from . import permissions  # noqa: F401  (registers permission codes)

from django.apps import AppConfig


class IntegrationsConfig(AppConfig):
    """Machine-facing API for n8n (``/integrations/n8n/*``) and the daily summary.
    Sits above the business apps because it reads and acts on all of them."""

    name = "apps.integrations"
    label = "integrations"
    verbose_name = "Integrations"

    def ready(self) -> None:
        from . import permissions  # noqa: F401  (registers permission codes)

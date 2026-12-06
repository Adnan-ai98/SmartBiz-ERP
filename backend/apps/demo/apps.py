from django.apps import AppConfig


class DemoConfig(AppConfig):
    """Development helpers that combine several modules (top import layer, no models)."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.demo"

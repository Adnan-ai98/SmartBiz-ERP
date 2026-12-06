"""A throwaway TenantModel used only by tests (installed in test settings only)."""

from django.db import models

from apps.organizations.tenancy import TenantModel


class Widget(TenantModel):
    name = models.CharField(max_length=100)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "name"], name="widget_org_name_uniq")
        ]


class Gadget(TenantModel):
    widget = models.ForeignKey(Widget, on_delete=models.CASCADE)

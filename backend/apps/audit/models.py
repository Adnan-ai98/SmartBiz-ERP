"""
Append-only audit log.

Services write rows explicitly with ``audit.services.record()`` inside the same
transaction as the change (not via Django signals: signals miss queryset
updates and hide control flow). A database trigger rejects UPDATE and DELETE,
so not even a bug or an admin shell can rewrite history.

The FK to Organization is declared by string, so this app does not import the
organizations package. That lets organizations' own services (members, roles,
invitations) write audit rows without an import cycle.
"""

from django.conf import settings
from django.db import models

from apps.core.ids import new_uuid


class ActorType(models.TextChoices):
    USER = "user", "User"
    API_KEY = "api_key", "API key"
    SYSTEM = "system", "System"
    AI = "ai", "AI assistant"


class AuditLog(models.Model):
    id = models.UUIDField(primary_key=True, default=new_uuid, editable=False)
    organization = models.ForeignKey(
        "organizations.Organization", on_delete=models.RESTRICT, related_name="+"
    )
    actor_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    actor_type = models.CharField(max_length=20, choices=ActorType.choices, default=ActorType.USER)
    action = models.CharField(max_length=100)
    entity_type = models.CharField(max_length=100)
    entity_id = models.UUIDField(null=True, blank=True)
    entity_label = models.CharField(max_length=255, blank=True)
    changes = models.JSONField(default=dict, blank=True)
    request_id = models.CharField(max_length=64, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=False)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["organization", "-created_at"], name="audit_org_created_idx"),
            models.Index(
                fields=["organization", "entity_type", "entity_id"], name="audit_org_entity_idx"
            ),
            models.Index(
                fields=["organization", "actor_user", "-created_at"], name="audit_org_actor_idx"
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(actor_type__in=ActorType.values), name="audit_actor_type_valid"
            )
        ]

    def __str__(self) -> str:
        return f"{self.action} {self.entity_type}:{self.entity_id}"

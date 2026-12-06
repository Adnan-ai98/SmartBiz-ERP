from django.contrib import admin

from .models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = [
        "created_at",
        "organization",
        "actor_user",
        "action",
        "entity_type",
        "entity_label",
    ]
    list_filter = ["actor_type", "entity_type"]
    search_fields = ["action", "entity_label", "actor_user__email"]

    def has_change_permission(self, request, obj=None):  # append-only
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request):
        return False

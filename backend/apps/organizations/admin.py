from django.contrib import admin

from .models import Membership, NumberSequence, Organization


class MembershipInline(admin.TabularInline):
    model = Membership
    extra = 0
    autocomplete_fields = ["user"]


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ["name", "slug", "base_currency", "timezone", "locale", "status", "created_at"]
    list_filter = ["status", "base_currency"]
    search_fields = ["name", "slug", "legal_name"]
    readonly_fields = ["id", "created_at", "updated_at"]
    inlines = [MembershipInline]


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ["user", "organization", "status", "is_owner", "joined_at"]
    list_filter = ["status", "is_owner"]
    search_fields = ["user__email", "organization__name"]
    autocomplete_fields = ["user", "organization"]


@admin.register(NumberSequence)
class NumberSequenceAdmin(admin.ModelAdmin):
    list_display = ["organization", "doc_type", "year", "next_value"]
    list_filter = ["doc_type", "year"]

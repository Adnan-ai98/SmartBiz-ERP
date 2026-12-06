"""
Role-based access control: syncing codes, seeding roles, effective permissions.

Effective permissions of a membership are cached (Redis in dev/prod) under a
per-organization *version* number. Any change to roles or role assignments in
an organization bumps the version, which makes every cached entry for that
organization stale at once. No need to find and delete individual keys.
"""

from __future__ import annotations

from typing import Any

from django.core.cache import cache
from django.db import transaction

from .models import Membership, Organization, Permission, Role
from .permissions import DEFAULT_ROLES, all_codes

CACHE_TTL = 60 * 10


@transaction.atomic
def sync_permissions() -> dict[str, int]:
    """Make the Permission table match the code registry, refresh system roles."""
    registry = all_codes()
    existing = {p.code: p for p in Permission.objects.all()}
    created = updated = 0
    for code, (module, description) in registry.items():
        perm = existing.get(code)
        if perm is None:
            Permission.objects.create(code=code, module=module, description=description)
            created += 1
        elif (perm.module, perm.description) != (module, description):
            perm.module, perm.description = module, description
            perm.save(update_fields=["module", "description"])
            updated += 1
    stale = [c for c in existing if c not in registry]
    deleted = Permission.objects.filter(code__in=stale).delete()[0] if stale else 0
    for org in Organization.objects.all():
        ensure_default_roles(org)
    return {"created": created, "updated": updated, "deleted": deleted}


def ensure_default_roles(organization: Organization) -> list[Role]:
    """Create missing system roles and set their permissions from the templates."""
    perms_by_code = {p.code: p for p in Permission.objects.all()}
    roles = []
    for tpl in DEFAULT_ROLES:
        role, _ = Role.objects.get_or_create(
            organization=organization,
            system_key=tpl.key,
            defaults={"name": tpl.name, "description": tpl.description, "is_system": True},
        )
        wanted = [perms_by_code[c] for c in tpl.resolve(list(perms_by_code))]
        role.permissions.set(wanted)
        roles.append(role)
    bump_permissions_version(organization)
    return roles


def sync_after_migrate(**kwargs: Any) -> None:
    # Runs after `migrate` (including the test database setup).
    sync_permissions()


def _version_key(org_id: Any) -> str:
    return f"permver:{org_id}"


def bump_permissions_version(organization: Organization | Any) -> None:
    key = _version_key(getattr(organization, "pk", organization))
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 2, timeout=None)


def effective_permissions(membership: Membership) -> frozenset[str]:
    """All permission codes of an active membership. Owners have every code."""
    if not membership.is_active:
        return frozenset()
    if membership.is_owner:
        return frozenset(all_codes())
    version = cache.get_or_set(_version_key(membership.organization_id), 1, timeout=None)
    key = f"perms:{membership.organization_id}:{version}:{membership.pk}"
    cached = cache.get(key)
    if cached is not None:
        return frozenset(cached)
    codes = set(
        Permission.objects.filter(roles__memberships=membership).values_list("code", flat=True)
    )
    cache.set(key, sorted(codes), timeout=CACHE_TTL)
    return frozenset(codes)

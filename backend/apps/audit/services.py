"""Write audit rows. Call inside the same transaction as the change."""

from __future__ import annotations

import datetime as dt
import decimal
import uuid
from typing import Any

from apps.core.middleware import get_client_meta, get_request_id

from .models import ActorType, AuditLog


def _jsonable(value: Any) -> Any:
    if isinstance(value, decimal.Decimal):
        return str(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dt.datetime | dt.date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [_jsonable(v) for v in value]
    return value


def diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """{"field": {"from": old, "to": new}} for fields that changed."""
    out: dict[str, dict[str, Any]] = {}
    for key in sorted(set(before) | set(after)):
        if before.get(key) != after.get(key):
            out[key] = {"from": _jsonable(before.get(key)), "to": _jsonable(after.get(key))}
    return out


def record(
    *,
    organization: Any,
    actor: Any | None,
    action: str,
    entity_type: str,
    entity_id: Any | None = None,
    entity_label: str = "",
    changes: dict[str, Any] | None = None,
    actor_type: str = ActorType.USER,
) -> AuditLog:
    """Append one audit row. ``organization`` is an Organization (or its id)."""
    meta = get_client_meta()
    if actor is None and actor_type == ActorType.USER:
        actor_type = ActorType.SYSTEM
    return AuditLog.objects.create(
        organization_id=getattr(organization, "pk", organization),
        actor_user=actor if actor is not None and getattr(actor, "pk", None) else None,
        actor_type=actor_type,
        action=action,
        entity_type=entity_type,
        entity_id=getattr(entity_id, "pk", entity_id),
        entity_label=entity_label[:255],
        changes=_jsonable(changes or {}),
        request_id=get_request_id() or "",
        ip_address=meta["ip_address"],
        user_agent=meta["user_agent"] or "",
    )

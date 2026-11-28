"""Append-only audit logging service with secret scrubbing."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from p2p_observability.logging import (
    get_current_trace_id,
    merchant_id_var,
    order_id_var,
    sanitize_payload,
    trader_id_var,
)
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.db.models import AuditLog


async def record_audit_log(
    session: AsyncSession,
    *,
    actor_type: str,
    actor_id: str | None,
    action: str,
    payload: dict[str, Any] | None = None,
    order_id: UUID | None = None,
    merchant_id: UUID | None = None,
    trader_id: UUID | None = None,
    trace_id: str | None = None,
) -> AuditLog:
    """Append an immutable audit log record with sanitized payload."""
    entry = AuditLog(
        actor_type=actor_type,
        actor_id=actor_id,
        action=action,
        trace_id=trace_id or get_current_trace_id(),
        order_id=order_id or (UUID(order_id_var.get()) if order_id_var.get() else None),
        merchant_id=merchant_id
        or (UUID(merchant_id_var.get()) if merchant_id_var.get() else None),
        trader_id=trader_id
        or (UUID(trader_id_var.get()) if trader_id_var.get() else None),
        payload_sanitized=sanitize_payload(payload or {}),
    )
    session.add(entry)
    return entry

"""Trader workspace façade service: balances, shift toggle, bank profiles, order pool, and execution lifecycle.

Decomposed into cohesive modules:
- p2p_api.services.trader_profile: balance queries, shifts, and bank account limits.
- p2p_api.services.order_matching: pool discovery, order locking, and rerouting.
- p2p_api.services.receipts: receipt upload, pdf parsing, and payment settlements.
- p2p_api.services.disputes: dispute opening and collateral/escrow re-reserving.
"""

from __future__ import annotations

import sys
from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID

from p2p_domain.pdf_receipt import verify_pdf_receipt
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import Settings
from p2p_api.db.models import (
    Order,
    Receipt,
    Trader,
)
from p2p_api.services.disputes import (
    open_trader_dispute,
    rereserve_trader_collateral_for_dispute,
    rereserve_user_escrow_for_dispute,
)
from p2p_api.services.notifications import notify_trader_order_status
from p2p_api.services.order_matching import (
    _as_utc,
    get_trader_order,
    list_order_pool,
    list_trader_orders,
)
from p2p_api.services.order_matching import (
    accept_order_by_trader as _accept_order_by_trader,
)
from p2p_api.services.order_matching import (
    mark_awaiting_receipt as _mark_awaiting_receipt,
)
from p2p_api.services.order_matching import (
    reroute_or_expire_processing_order as _reroute_or_expire_processing_order,
)
from p2p_api.services.receipts import (
    submit_receipt_pdf as _submit_receipt_pdf,
)
from p2p_api.services.receipts import (
    upload_and_record_dispute_receipt,
)
from p2p_api.services.storage import S3ReceiptStorage
from p2p_api.services.trader_profile import (
    TraderBalances,
    get_trader_balances,
    list_trader_bank_accounts,
    set_trader_shift,
    update_trader_telegram,
    upsert_trader_bank_account,
)

if TYPE_CHECKING:
    from redis.asyncio import Redis


async def accept_order_by_trader(
    session: AsyncSession,
    *,
    redis_client: Redis | None,
    settings: Settings,
    order_id: UUID,
    trader: Trader,
    now: datetime | None = None,
    **kwargs: Any,
) -> Order:
    """Trader accepts a created order, locking USDT from Available -> Frozen."""
    current_mod = sys.modules.get(__name__)
    notify_fn = getattr(
        current_mod, "notify_trader_order_status", notify_trader_order_status
    )
    kwargs.setdefault("notify_trader_fn", notify_fn)
    return await _accept_order_by_trader(
        session,
        redis_client=redis_client,
        settings=settings,
        order_id=order_id,
        trader=trader,
        now=now,
        **kwargs,
    )


async def mark_awaiting_receipt(
    session: AsyncSession,
    *,
    settings: Settings,
    order_id: UUID,
    trader_id: UUID,
    now: datetime | None = None,
    **kwargs: Any,
) -> Order:
    """Trader presses 'I paid (Awaiting receipt)', blocking re-route for 3-5 minutes."""
    current_mod = sys.modules.get(__name__)
    notify_fn = getattr(
        current_mod, "notify_trader_order_status", notify_trader_order_status
    )
    kwargs.setdefault("notify_trader_fn", notify_fn)
    return await _mark_awaiting_receipt(
        session,
        settings=settings,
        order_id=order_id,
        trader_id=trader_id,
        now=now,
        **kwargs,
    )


async def submit_receipt_pdf(
    session: AsyncSession,
    *,
    settings: Settings,
    order_id: UUID,
    trader_id: UUID,
    pdf_bytes: bytes,
    mime_type: str,
    storage_key: str | None = None,
    now: datetime | None = None,
    redis_client: Redis | None = None,
    **kwargs: Any,
) -> tuple[Order, Receipt]:
    """Verify PDF receipt; settle order to paid or move to on_hold on verification failure."""
    current_mod = sys.modules.get(__name__)
    verify_fn = getattr(current_mod, "verify_pdf_receipt", verify_pdf_receipt)
    notify_fn = getattr(
        current_mod, "notify_trader_order_status", notify_trader_order_status
    )
    kwargs.setdefault("verify_receipt_fn", verify_fn)
    kwargs.setdefault("notify_trader_fn", notify_fn)
    return await _submit_receipt_pdf(
        session,
        settings=settings,
        order_id=order_id,
        trader_id=trader_id,
        pdf_bytes=pdf_bytes,
        mime_type=mime_type,
        storage_key=storage_key,
        now=now,
        redis_client=redis_client,
        **kwargs,
    )


async def reroute_or_expire_processing_order(
    session: AsyncSession,
    *,
    settings: Settings,
    order_id: UUID,
    actor_type: str,
    trader_id: UUID | None = None,
    now: datetime | None = None,
    **kwargs: Any,
) -> Order:
    """Release escrow and either re-route to created (TTL > 120s) or mark expired."""
    current_mod = sys.modules.get(__name__)
    notify_fn = getattr(
        current_mod, "notify_trader_order_status", notify_trader_order_status
    )
    kwargs.setdefault("notify_trader_fn", notify_fn)
    return await _reroute_or_expire_processing_order(
        session,
        settings=settings,
        order_id=order_id,
        actor_type=actor_type,
        trader_id=trader_id,
        now=now,
        **kwargs,
    )


__all__ = [
    "_as_utc",
    "TraderBalances",
    "get_trader_balances",
    "set_trader_shift",
    "upsert_trader_bank_account",
    "list_trader_bank_accounts",
    "update_trader_telegram",
    "list_order_pool",
    "list_trader_orders",
    "get_trader_order",
    "accept_order_by_trader",
    "mark_awaiting_receipt",
    "reroute_or_expire_processing_order",
    "upload_and_record_dispute_receipt",
    "submit_receipt_pdf",
    "rereserve_trader_collateral_for_dispute",
    "rereserve_user_escrow_for_dispute",
    "open_trader_dispute",
    "verify_pdf_receipt",
    "S3ReceiptStorage",
    "notify_trader_order_status",
]

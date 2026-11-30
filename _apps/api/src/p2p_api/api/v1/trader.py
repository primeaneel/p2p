"""Trader Workspace API v1 endpoints."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, Query, UploadFile, status
from p2p_domain.enums import OrderStatus, OwnerType
from p2p_domain.exceptions import InvalidPayloadError

from p2p_api.api.deps import AuthTraderDep, DbSessionDep, RedisDep, SettingsDep
from p2p_api.api.schemas import (
    DisputeMessageResponse,
    OpenDisputeResponse,
    ReceiptSubmitResponse,
    SetupTotpResponse,
    TraderBankProfileRequest,
    TraderBankProfileResponse,
    TraderOrderQrResponse,
    TraderOrderSummaryResponse,
    TraderProfileResponse,
    TraderShiftRequest,
    TraderTelegramLinkRequest,
    WhitelistAddressRequest,
    WhitelistAddressResponse,
    WithdrawalCreateRequest,
    WithdrawalResponse,
)
from p2p_api.api.v1._mappers import (
    to_dispute_message_response,
    to_trader_order_summary,
    to_withdrawal_response,
)
from p2p_api.services.cache import (
    build_cache_key,
    get_cached_json,
    set_cached_json,
)
from p2p_api.services.finance_ops import (
    configure_whitelist_address,
    list_owner_withdrawals,
    request_withdrawal,
    setup_owner_totp,
)
from p2p_api.services.orders import (
    accept_order_by_trader,
    add_dispute_message,
    dispatch_order_status_webhook,
    list_dispute_messages,
    mark_awaiting_receipt,
    reroute_or_expire_processing_order,
    submit_receipt_pdf,
)
from p2p_api.services.trader import (
    get_trader_balances,
    get_trader_order,
    list_order_pool,
    list_trader_bank_accounts,
    list_trader_orders,
    open_trader_dispute,
    set_trader_shift,
    update_trader_telegram,
    upsert_trader_bank_account,
)

router = APIRouter(prefix="/v1/trader", tags=["trader"])


@router.get("/me", response_model=TraderProfileResponse)
async def get_trader_profile(
    trader: AuthTraderDep,
    session: DbSessionDep,
) -> TraderProfileResponse:
    """Return authenticated trader profile and segmented USDT balances."""
    balances = await get_trader_balances(session, trader_id=trader.id)
    return TraderProfileResponse(
        trader_id=trader.id,
        name=trader.name,
        is_online=trader.is_online,
        is_banned=trader.is_banned,
        spread_rate=f"{trader.spread_rate:.6f}",
        consecutive_skips=trader.consecutive_skips,
        min_order_rub=f"{trader.min_order_rub:.2f}",
        max_order_rub=f"{trader.max_order_rub:.2f}",
        available_usdt=f"{balances.available_usdt:.6f}",
        frozen_usdt=f"{balances.frozen_usdt:.6f}",
        insurance_usdt=f"{balances.insurance_usdt:.6f}",
        insurance_locked_until=trader.insurance_locked_until,
        telegram_chat_id=trader.telegram_chat_id,
    )


@router.post("/shift", response_model=TraderProfileResponse)
async def toggle_trader_shift(
    payload: TraderShiftRequest,
    trader: AuthTraderDep,
    session: DbSessionDep,
    settings: SettingsDep,
) -> TraderProfileResponse:
    """Toggle online/offline shift status and update optional RUB amount filters."""
    updated = await set_trader_shift(
        session,
        settings=settings,
        trader_id=trader.id,
        is_online=payload.is_online,
        min_order_rub=payload.min_order_rub,
        max_order_rub=payload.max_order_rub,
    )
    balances = await get_trader_balances(session, trader_id=updated.id)
    return TraderProfileResponse(
        trader_id=updated.id,
        name=updated.name,
        is_online=updated.is_online,
        is_banned=updated.is_banned,
        spread_rate=f"{updated.spread_rate:.6f}",
        consecutive_skips=updated.consecutive_skips,
        min_order_rub=f"{updated.min_order_rub:.2f}",
        max_order_rub=f"{updated.max_order_rub:.2f}",
        available_usdt=f"{balances.available_usdt:.6f}",
        frozen_usdt=f"{balances.frozen_usdt:.6f}",
        insurance_usdt=f"{balances.insurance_usdt:.6f}",
        insurance_locked_until=updated.insurance_locked_until,
        telegram_chat_id=updated.telegram_chat_id,
    )


@router.post("/telegram", response_model=TraderProfileResponse)
async def link_trader_telegram(
    payload: TraderTelegramLinkRequest,
    trader: AuthTraderDep,
    session: DbSessionDep,
) -> TraderProfileResponse:
    """Link or unlink Telegram chat ID for order push notifications ([MVP] §4.2)."""
    updated = await update_trader_telegram(
        session, trader_id=trader.id, telegram_chat_id=payload.telegram_chat_id
    )
    balances = await get_trader_balances(session, trader_id=updated.id)
    return TraderProfileResponse(
        trader_id=updated.id,
        name=updated.name,
        is_online=updated.is_online,
        is_banned=updated.is_banned,
        spread_rate=f"{updated.spread_rate:.6f}",
        consecutive_skips=updated.consecutive_skips,
        min_order_rub=f"{updated.min_order_rub:.2f}",
        max_order_rub=f"{updated.max_order_rub:.2f}",
        available_usdt=f"{balances.available_usdt:.6f}",
        frozen_usdt=f"{balances.frozen_usdt:.6f}",
        insurance_usdt=f"{balances.insurance_usdt:.6f}",
        insurance_locked_until=updated.insurance_locked_until,
        telegram_chat_id=updated.telegram_chat_id,
    )


@router.get("/banks", response_model=list[TraderBankProfileResponse])
async def get_trader_banks(
    trader: AuthTraderDep,
    session: DbSessionDep,
) -> list[TraderBankProfileResponse]:
    """List trader's bank/card profiles."""
    accounts = await list_trader_bank_accounts(session, trader_id=trader.id)
    return [
        TraderBankProfileResponse(
            bank_account_id=acc.id,
            bank_name=acc.bank_name,
            account_label=acc.account_label,
            daily_limit_rub=f"{acc.daily_limit_rub:.2f}",
            daily_used_rub=f"{acc.daily_used_rub:.2f}",
            is_active=acc.is_active,
        )
        for acc in accounts
    ]


@router.post(
    "/banks",
    response_model=TraderBankProfileResponse,
    status_code=status.HTTP_201_CREATED,
)
async def save_trader_bank(
    payload: TraderBankProfileRequest,
    trader: AuthTraderDep,
    session: DbSessionDep,
) -> TraderBankProfileResponse:
    """Create/activate the trader's Starter tier bank profile with daily RUB limit."""
    acc = await upsert_trader_bank_account(
        session,
        trader_id=trader.id,
        bank_name=payload.bank_name,
        account_label=payload.account_label,
        daily_limit_rub=payload.daily_limit_rub,
    )
    return TraderBankProfileResponse(
        bank_account_id=acc.id,
        bank_name=acc.bank_name,
        account_label=acc.account_label,
        daily_limit_rub=f"{acc.daily_limit_rub:.2f}",
        daily_used_rub=f"{acc.daily_used_rub:.2f}",
        is_active=acc.is_active,
    )


@router.get("/orders/pool", response_model=list[TraderOrderSummaryResponse])
@router.get("/orderbook", response_model=list[TraderOrderSummaryResponse])
async def get_order_pool(
    trader: AuthTraderDep,
    session: DbSessionDep,
    settings: SettingsDep,
    redis_client: RedisDep,
    min_amount_rub: Annotated[str | None, Query()] = None,
    max_amount_rub: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[TraderOrderSummaryResponse]:
    """List open FCFS orders in the common pool matching trader and Starter filters with brief caching."""
    try:
        parsed_min = Decimal(min_amount_rub) if min_amount_rub is not None else None
        parsed_max = Decimal(max_amount_rub) if max_amount_rub is not None else None
    except Exception as exc:
        raise InvalidPayloadError("Invalid RUB filter decimal format") from exc

    cache_key = build_cache_key(
        "order_pool",
        str(trader.id),
        str(parsed_min),
        str(parsed_max),
        str(limit),
    )
    cached = await get_cached_json(redis_client, cache_key)
    if cached is not None:
        return [TraderOrderSummaryResponse.model_validate(item) for item in cached]

    orders = await list_order_pool(
        session,
        settings=settings,
        trader=trader,
        min_amount_rub=parsed_min,
        max_amount_rub=parsed_max,
        limit=limit,
    )
    result = [to_trader_order_summary(o) for o in orders]
    await set_cached_json(
        redis_client,
        cache_key,
        [r.model_dump() for r in result],
        ttl_seconds=3,
    )
    return result


@router.get("/orders", response_model=list[TraderOrderSummaryResponse])
async def get_my_orders(
    trader: AuthTraderDep,
    session: DbSessionDep,
    status_filter: Annotated[OrderStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[TraderOrderSummaryResponse]:
    """List orders assigned to the authenticated trader."""
    orders = await list_trader_orders(
        session,
        trader_id=trader.id,
        status_filter=status_filter,
        limit=limit,
    )
    return [to_trader_order_summary(o) for o in orders]


@router.get("/orders/{order_id}", response_model=TraderOrderSummaryResponse)
async def get_my_order_by_id(
    order_id: UUID,
    trader: AuthTraderDep,
    session: DbSessionDep,
) -> TraderOrderSummaryResponse:
    """Get details of a specific order assigned to the authenticated trader."""
    order = await get_trader_order(session, trader_id=trader.id, order_id=order_id)
    return to_trader_order_summary(order)


@router.get("/orders/{order_id}/qr", response_model=TraderOrderQrResponse)
async def get_trader_order_qr(
    order_id: UUID,
    trader: AuthTraderDep,
    session: DbSessionDep,
) -> TraderOrderQrResponse:
    """Get QR payload and mobile banking deep link for 1-click payment ([MVP] §4.2)."""
    order = await get_trader_order(session, trader_id=trader.id, order_id=order_id)
    return TraderOrderQrResponse(
        order_id=order.id,
        qr_payload=order.qr_payload,
        deep_link=order.qr_payload,
        amount_rub=f"{order.amount_rub:.2f}",
        expires_at=order.expires_at,
    )


@router.get(
    "/orders/{order_id}/dispute/messages",
    response_model=list[DisputeMessageResponse],
)
async def get_trader_dispute_messages(
    order_id: UUID,
    trader: AuthTraderDep,
    session: DbSessionDep,
) -> list[DisputeMessageResponse]:
    """Fetch the chat message history of an order dispute for the trader."""
    messages = await list_dispute_messages(
        session,
        order_id=order_id,
        trader_id=trader.id,
    )
    return [to_dispute_message_response(m) for m in messages]


@router.post("/orders/{order_id}/accept", response_model=TraderOrderSummaryResponse)
async def accept_pool_order(
    order_id: UUID,
    trader: AuthTraderDep,
    session: DbSessionDep,
    redis_client: RedisDep,
    settings: SettingsDep,
) -> TraderOrderSummaryResponse:
    """Accept an order from the pool, locking USDT escrow from Available to Frozen."""
    order = await accept_order_by_trader(
        session,
        redis_client=redis_client,
        settings=settings,
        order_id=order_id,
        trader=trader,
    )
    await dispatch_order_status_webhook(session, settings=settings, order=order)
    return to_trader_order_summary(order)


@router.post(
    "/orders/{order_id}/awaiting-receipt",
    response_model=TraderOrderSummaryResponse,
)
@router.post(
    "/orders/{order_id}/confirm-payment",
    response_model=TraderOrderSummaryResponse,
)
async def confirm_i_paid(
    order_id: UUID,
    trader: AuthTraderDep,
    session: DbSessionDep,
    settings: SettingsDep,
) -> TraderOrderSummaryResponse:
    """Press 'I paid (Awaiting receipt)' to block re-route during PDF generation."""
    order = await mark_awaiting_receipt(
        session,
        settings=settings,
        order_id=order_id,
        trader_id=trader.id,
    )
    await dispatch_order_status_webhook(session, settings=settings, order=order)
    return to_trader_order_summary(order)


@router.post("/orders/{order_id}/receipt", response_model=ReceiptSubmitResponse)
async def upload_order_receipt(
    order_id: UUID,
    trader: AuthTraderDep,
    session: DbSessionDep,
    settings: SettingsDep,
    redis_client: RedisDep,
    file: Annotated[UploadFile, File(...)],
) -> ReceiptSubmitResponse:
    """Upload PDF payment receipt for automatic verification and settlement."""
    pdf_bytes = await file.read()
    if not pdf_bytes:
        raise InvalidPayloadError("Uploaded PDF receipt is empty")

    order, receipt = await submit_receipt_pdf(
        session,
        settings=settings,
        order_id=order_id,
        trader_id=trader.id,
        pdf_bytes=pdf_bytes,
        mime_type=file.content_type or "application/octet-stream",
        redis_client=redis_client,
    )
    await dispatch_order_status_webhook(session, settings=settings, order=order)
    return ReceiptSubmitResponse(
        order_id=order.id,
        order_status=order.status,
        receipt_id=receipt.id,
        verification_status=receipt.verification_status,
        failure_reason=receipt.failure_reason,
    )


@router.post("/orders/{order_id}/cancel", response_model=TraderOrderSummaryResponse)
async def cancel_accepted_order(
    order_id: UUID,
    trader: AuthTraderDep,
    session: DbSessionDep,
    settings: SettingsDep,
) -> TraderOrderSummaryResponse:
    """Cancel an accepted order (reroutes to pool if QR TTL > 120s, else expires)."""
    order = await reroute_or_expire_processing_order(
        session,
        settings=settings,
        order_id=order_id,
        actor_type=OwnerType.TRADER.value,
        trader_id=trader.id,
    )
    await dispatch_order_status_webhook(session, settings=settings, order=order)
    return to_trader_order_summary(order)


@router.post(
    "/orders/{order_id}/dispute/messages",
    response_model=DisputeMessageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def post_trader_dispute_message(
    order_id: UUID,
    trader: AuthTraderDep,
    session: DbSessionDep,
    settings: SettingsDep,
    message: Annotated[str, Form(min_length=1, max_length=2000)],
    file: Annotated[UploadFile | None, File()] = None,
) -> DisputeMessageResponse:
    """Attach a comment and optional screenshot/video evidence to a dispute."""
    attachment_bytes = await file.read() if file is not None else None
    msg = await add_dispute_message(
        session,
        settings=settings,
        order_id=order_id,
        sender_type=OwnerType.TRADER.value,
        sender_id=str(trader.id),
        message=message,
        attachment_bytes=attachment_bytes,
        attachment_content_type=file.content_type if file is not None else None,
        attachment_filename=file.filename if file is not None else None,
        trader_id=trader.id,
    )
    return to_dispute_message_response(msg)


@router.post(
    "/orders/{order_id}/dispute",
    response_model=OpenDisputeResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_trader_dispute(
    order_id: UUID,
    trader: AuthTraderDep,
    session: DbSessionDep,
    settings: SettingsDep,
    reason: Annotated[str, Form(min_length=3, max_length=500)],
    file: Annotated[UploadFile, File()],
    comment: Annotated[str | None, Form()] = None,
) -> OpenDisputeResponse:
    """Appeal an expired order with PDF bank receipt proof ([MVP] §4.2, docs/API_CONTRACTS.md)."""
    pdf_bytes = await file.read()
    dispute, order, receipt_url = await open_trader_dispute(
        session,
        settings=settings,
        trader_id=trader.id,
        order_id=order_id,
        reason=reason,
        pdf_bytes=pdf_bytes,
        mime_type=file.content_type or "application/pdf",
        comment=comment,
    )
    return OpenDisputeResponse(
        dispute_id=dispute.id,
        order_id=order.id,
        status=order.status,
        reason=dispute.reason,
        evidence_url=receipt_url,
        created_at=dispute.created_at,
    )


@router.post("/security/2fa/setup", response_model=SetupTotpResponse)
async def setup_trader_2fa(
    trader: AuthTraderDep,
    session: DbSessionDep,
) -> SetupTotpResponse:
    """Generate and bind a 2FA TOTP secret for the trader."""
    secret, uri = await setup_owner_totp(
        session,
        owner_type=OwnerType.TRADER,
        owner_id=trader.id,
    )
    return SetupTotpResponse(secret=secret, provisioning_uri=uri)


@router.post("/security/whitelist", response_model=WhitelistAddressResponse)
async def update_trader_whitelist(
    payload: WhitelistAddressRequest,
    trader: AuthTraderDep,
    session: DbSessionDep,
    settings: SettingsDep,
) -> WhitelistAddressResponse:
    """Update trader withdrawal whitelist address with 2FA and 24h security lock."""
    unlock_at = await configure_whitelist_address(
        session,
        settings=settings,
        owner_type=OwnerType.TRADER,
        owner_id=trader.id,
        address=payload.address,
        totp_code=payload.totp_code,
    )
    return WhitelistAddressResponse(
        whitelist_address=payload.address.strip(),
        whitelist_unlock_at=unlock_at,
    )


@router.post(
    "/withdrawals",
    response_model=WithdrawalResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_trader_withdrawal(
    payload: WithdrawalCreateRequest,
    trader: AuthTraderDep,
    session: DbSessionDep,
    redis_client: RedisDep,
    settings: SettingsDep,
) -> WithdrawalResponse:
    """Request a USDT withdrawal (enforces 50 USDT min, network fee, 2FA, whitelist, 24h cooldown)."""
    withdrawal = await request_withdrawal(
        session,
        settings=settings,
        owner_type=OwnerType.TRADER,
        owner_id=trader.id,
        target_address=payload.target_address,
        amount_usdt=payload.amount_usdt,
        totp_code=payload.totp_code,
        redis_client=redis_client,
    )
    return to_withdrawal_response(withdrawal)


@router.get("/withdrawals", response_model=list[WithdrawalResponse])
async def get_trader_withdrawals(
    trader: AuthTraderDep,
    session: DbSessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[WithdrawalResponse]:
    """List trader's recent withdrawals."""
    rows = await list_owner_withdrawals(
        session,
        owner_type=OwnerType.TRADER,
        owner_id=trader.id,
        limit=limit,
    )
    return [to_withdrawal_response(w) for w in rows]

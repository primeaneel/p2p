"""Admin & Dispute Resolution Center API v1 endpoints."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile, status
from p2p_domain.blockchain import (
    DEFAULT_TRC20_ENERGY_NEW_ACCOUNT,
    DEFAULT_TRC20_ENERGY_REQUIRED,
)
from p2p_domain.enums import AccountType, OwnerType

from p2p_api.api.deps import AuthAdminDep, DbSessionDep, RedisDep, SettingsDep
from p2p_api.api.schemas import (
    AdminMerchantCreateRequest,
    AdminMerchantDepositRequest,
    AdminMerchantDepositResponse,
    AdminMerchantDetailResponse,
    AdminMerchantResponse,
    AdminMerchantUpdateRequest,
    AdminOrderDetailResponse,
    AdminSettingsResponse,
    AdminSettingsUpdateRequest,
    AdminTraderCreateRequest,
    AdminTraderDetailResponse,
    AdminTraderResponse,
    AdminUserDepositRequest,
    AdminUserDepositResponse,
    AuditLogResponse,
    DisputeDetailResponse,
    DisputeMessageResponse,
    DisputeResolveRequest,
    DisputeSummaryResponse,
    MaintenanceModeRequest,
    MaintenanceModeResponse,
    MerchantFeeRateUpdateRequest,
    PlatformPnlResponse,
    ReceiptDetailResponse,
    TraderDepositRequest,
    TraderDepositResponse,
    TraderOrderSummaryResponse,
    TronEnergyRentRequest,
    TronEnergyRentResponse,
    TronEnergyStatusResponse,
    WithdrawalConfirmRequest,
    WithdrawalFailRequest,
    WithdrawalResponse,
)
from p2p_api.api.v1._mappers import (
    to_admin_merchant_detail_response,
    to_admin_merchant_response,
    to_admin_order_detail_response,
    to_admin_trader_detail_response,
    to_admin_trader_response,
    to_audit_log_response,
    to_dispute_message_response,
    to_trader_order_summary,
    to_webhook_delivery_response,
    to_withdrawal_response,
)
from p2p_api.db.redis import is_maintenance_mode
from p2p_api.services.admin import (
    create_merchant,
    create_trader,
    get_admin_merchant,
    get_admin_order,
    get_admin_trader,
    get_dispute_details,
    get_platform_pnl_report,
    get_platform_settings,
    list_admin_orders,
    list_audit_logs,
    list_disputes,
    list_merchants,
    list_traders,
    set_maintenance_mode,
    update_merchant_fee_rate,
    update_merchant_status,
    update_platform_settings,
    update_trader_ban_status,
)
from p2p_api.services.finance_ops import (
    confirm_withdrawal,
    deposit_owner_usdt,
    fail_withdrawal,
    list_withdrawals,
)
from p2p_api.services.orders import (
    add_dispute_message,
    dispatch_order_status_webhook,
    resolve_dispute,
)
from p2p_api.services.tron_energy import TronFeeStationService
from p2p_api.services.tron_signer import TronSignerService
from p2p_api.tasks.webhooks import redeliver_order_webhook_async

router = APIRouter(prefix="/v1/admin", tags=["admin"])


@router.get("/maintenance", response_model=MaintenanceModeResponse)
async def get_maintenance_status(
    _admin: AuthAdminDep,
    redis_client: RedisDep,
) -> MaintenanceModeResponse:
    """Read current system:maintenance_mode flag from Redis."""
    return MaintenanceModeResponse(
        maintenance_mode=await is_maintenance_mode(redis_client)
    )


@router.post("/maintenance", response_model=MaintenanceModeResponse)
async def toggle_maintenance_status(
    payload: MaintenanceModeRequest,
    _admin: AuthAdminDep,
    session: DbSessionDep,
    redis_client: RedisDep,
) -> MaintenanceModeResponse:
    """Enable or disable global maintenance mode."""
    enabled = await set_maintenance_mode(
        session,
        redis_client=redis_client,
        enabled=payload.enabled,
    )
    return MaintenanceModeResponse(maintenance_mode=enabled)


@router.get("/settings", response_model=AdminSettingsResponse)
async def get_settings_endpoint(
    _admin: AuthAdminDep,
    settings: SettingsDep,
    redis_client: RedisDep,
) -> AdminSettingsResponse:
    """Read global platform parameters and financial tariffs."""
    data = await get_platform_settings(settings, redis_client)
    return AdminSettingsResponse(**data)


@router.patch("/settings", response_model=AdminSettingsResponse)
async def patch_settings_endpoint(
    payload: AdminSettingsUpdateRequest,
    _admin: AuthAdminDep,
    session: DbSessionDep,
    settings: SettingsDep,
    redis_client: RedisDep,
) -> AdminSettingsResponse:
    """Update global platform parameters (spread, fees, order limits) with audit logging."""
    data = await update_platform_settings(
        session,
        settings=settings,
        redis_client=redis_client,
        payload=payload,
    )
    return AdminSettingsResponse(**data)


@router.patch("/merchants/{merchant_id}/fee-rate")
async def patch_merchant_fee_rate(
    merchant_id: UUID,
    payload: MerchantFeeRateUpdateRequest,
    _admin: AuthAdminDep,
    session: DbSessionDep,
) -> dict[str, str]:
    """Update an individual merchant's platform fee rate."""
    merchant = await update_merchant_fee_rate(
        session,
        merchant_id=merchant_id,
        fee_rate=payload.fee_rate,
    )
    return {
        "merchant_id": str(merchant.id),
        "fee_rate": f"{merchant.fee_rate:.6f}",
    }


@router.post("/traders/{trader_id}/deposit", response_model=TraderDepositResponse)
async def credit_trader_deposit(
    trader_id: UUID,
    payload: TraderDepositRequest,
    _admin: AuthAdminDep,
    session: DbSessionDep,
) -> TraderDepositResponse:
    """Credit USDT deposit to trader's available or insurance account via ledger."""
    balance = await deposit_owner_usdt(
        session,
        owner_type=OwnerType.TRADER,
        owner_id=trader_id,
        amount_usdt=payload.amount_usdt,
        account_type=payload.account_type,
        idempotency_key=payload.idempotency_key,
    )
    return TraderDepositResponse(
        trader_id=trader_id,
        account_type=payload.account_type.value,
        balance_usdt=f"{balance:.6f}",
    )


@router.post("/users/{user_id}/deposit", response_model=AdminUserDepositResponse)
async def credit_user_deposit(
    user_id: UUID,
    payload: AdminUserDepositRequest,
    _admin: AuthAdminDep,
    session: DbSessionDep,
) -> AdminUserDepositResponse:
    """Credit USDT deposit directly to user's available balance via double-entry ledger."""
    balance = await deposit_owner_usdt(
        session,
        owner_type=OwnerType.USER,
        owner_id=user_id,
        amount_usdt=payload.amount_usdt,
        account_type=AccountType.USER_AVAILABLE,
        idempotency_key=payload.idempotency_key,
    )
    return AdminUserDepositResponse(
        user_id=user_id,
        amount_usdt=f"{payload.amount_usdt:.6f}",
        new_balance_usdt=f"{balance:.6f}",
    )


@router.get("/disputes", response_model=list[DisputeSummaryResponse])
async def get_disputes_queue(
    _admin: AuthAdminDep,
    session: DbSessionDep,
    unresolved_only: Annotated[bool, Query()] = True,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[DisputeSummaryResponse]:
    """List disputes for the Dispute Resolution Center."""
    disputes = await list_disputes(
        session, unresolved_only=unresolved_only, limit=limit
    )
    return [
        DisputeSummaryResponse(
            dispute_id=d.id,
            order_id=d.order_id,
            opened_by=d.opened_by,
            reason=d.reason,
            verdict=d.verdict,
            created_at=d.created_at,
            resolved_at=d.resolved_at,
        )
        for d in disputes
    ]


@router.get("/disputes/{order_id}", response_model=DisputeDetailResponse)
async def read_dispute_split_screen(
    order_id: UUID,
    _admin: AuthAdminDep,
    session: DbSessionDep,
    settings: SettingsDep,
) -> DisputeDetailResponse:
    """Fetch full split-screen dispute view (order, QR, PDF metadata/URL, chat, timeline)."""
    details = await get_dispute_details(session, settings=settings, order_id=order_id)
    return DisputeDetailResponse(
        dispute=DisputeSummaryResponse(
            dispute_id=details.dispute.id,
            order_id=details.dispute.order_id,
            opened_by=details.dispute.opened_by,
            reason=details.dispute.reason,
            verdict=details.dispute.verdict,
            created_at=details.dispute.created_at,
            resolved_at=details.dispute.resolved_at,
        ),
        order_id=details.order.id,
        order_status=details.order.status,
        amount_rub=f"{details.order.amount_rub:.2f}",
        amount_usdt=f"{details.order.amount_usdt:.6f}",
        rate_locked=f"{details.order.rate_locked:.6f}",
        qr_payload=details.order.qr_payload,
        user_id=details.order.user_id,
        merchant_id=details.order.merchant_id,
        trader_id=details.order.trader_id,
        receipts=[
            ReceiptDetailResponse(
                receipt_id=r.id,
                mime_type=r.mime_type,
                pdf_producer=r.pdf_producer,
                pdf_creator=r.pdf_creator,
                parsed_amount_rub=(
                    f"{r.parsed_amount_rub:.2f}"
                    if r.parsed_amount_rub is not None
                    else None
                ),
                parsed_paid_at=r.parsed_paid_at,
                verification_status=r.verification_status,
                failure_reason=r.failure_reason,
                receipt_url=details.receipt_urls[r.id],
                created_at=r.created_at,
            )
            for r in details.receipts
        ],
        messages=[to_dispute_message_response(m) for m in details.messages],
        audit_logs=[to_audit_log_response(a) for a in details.audit_logs],
        webhook_deliveries=[
            to_webhook_delivery_response(w) for w in details.webhook_deliveries
        ],
    )


@router.post(
    "/disputes/{order_id}/messages",
    response_model=DisputeMessageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def post_admin_dispute_message(
    order_id: UUID,
    _admin: AuthAdminDep,
    session: DbSessionDep,
    settings: SettingsDep,
    message: Annotated[str, Form(min_length=1, max_length=2000)],
    file: Annotated[UploadFile | None, File()] = None,
) -> DisputeMessageResponse:
    """Post an arbiter comment and optional attachment to a dispute thread."""
    attachment_bytes = await file.read() if file is not None else None
    msg = await add_dispute_message(
        session,
        settings=settings,
        order_id=order_id,
        sender_type="admin",
        sender_id="arbiter",
        message=message,
        attachment_bytes=attachment_bytes,
        attachment_content_type=file.content_type if file is not None else None,
        attachment_filename=file.filename if file is not None else None,
    )
    return to_dispute_message_response(msg)


@router.post("/disputes/{order_id}/resolve", response_model=TraderOrderSummaryResponse)
async def resolve_order_dispute(
    order_id: UUID,
    payload: DisputeResolveRequest,
    _admin: AuthAdminDep,
    session: DbSessionDep,
    settings: SettingsDep,
) -> TraderOrderSummaryResponse:
    """Resolve an active dispute with Resolved_Paid, Resolved_Failed, or Resolved_Penalty."""
    order = await resolve_dispute(
        session,
        order_id=order_id,
        verdict=payload.verdict,
        actual_rate=payload.actual_rate,
        penalty_usdt=payload.penalty_usdt,
    )
    await dispatch_order_status_webhook(session, settings=settings, order=order)
    return to_trader_order_summary(order)


@router.post("/orders/{order_id}/webhooks/redeliver")
async def admin_redeliver_order_webhook(
    order_id: UUID,
    _admin: AuthAdminDep,
    session: DbSessionDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    """Manually re-trigger merchant webhook delivery for an order ([MVP] §7.1)."""
    success = await redeliver_order_webhook_async(
        session, settings=settings, order_id=order_id
    )
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found for webhook redelivery",
        )
    return {"order_id": str(order_id), "redelivered": True}


@router.post("/withdrawals/{withdrawal_id}/confirm", response_model=WithdrawalResponse)
async def admin_confirm_withdrawal(
    withdrawal_id: UUID,
    payload: WithdrawalConfirmRequest,
    _admin: AuthAdminDep,
    session: DbSessionDep,
) -> WithdrawalResponse:
    """Confirm a pending USDT withdrawal after on-chain broadcast."""
    withdrawal = await confirm_withdrawal(
        session,
        withdrawal_id=withdrawal_id,
        tx_hash=payload.tx_hash,
    )
    return to_withdrawal_response(withdrawal)


@router.post(
    "/withdrawals/{withdrawal_id}/auto-payout",
    response_model=WithdrawalResponse,
)
async def admin_auto_payout_withdrawal(
    withdrawal_id: UUID,
    _admin: AuthAdminDep,
    session: DbSessionDep,
    settings: SettingsDep,
    redis_client: RedisDep,
) -> WithdrawalResponse:
    """Sign and broadcast a pending TRC-20 withdrawal via Hot Wallet Signer Service."""
    from sqlalchemy import select

    from p2p_api.db.models import Withdrawal

    signer = TronSignerService(settings, redis_client=redis_client)
    await signer.process_withdrawal_payout(session, withdrawal_id=withdrawal_id)
    withdrawal = (
        await session.execute(select(Withdrawal).where(Withdrawal.id == withdrawal_id))
    ).scalar_one()
    return to_withdrawal_response(withdrawal)


@router.post("/withdrawals/{withdrawal_id}/fail", response_model=WithdrawalResponse)
async def admin_fail_withdrawal(
    withdrawal_id: UUID,
    payload: WithdrawalFailRequest,
    _admin: AuthAdminDep,
    session: DbSessionDep,
) -> WithdrawalResponse:
    """Fail or cancel a pending withdrawal and refund frozen USDT to available."""
    withdrawal = await fail_withdrawal(
        session,
        withdrawal_id=withdrawal_id,
        reason=payload.reason,
        canceled=payload.canceled,
    )
    return to_withdrawal_response(withdrawal)


@router.get("/withdrawals", response_model=list[WithdrawalResponse])
async def admin_list_withdrawals(
    _admin: AuthAdminDep,
    session: DbSessionDep,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    owner_type: Annotated[OwnerType | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[WithdrawalResponse]:
    """List recent withdrawals across all traders and merchants for admin management."""
    rows = await list_withdrawals(
        session,
        status_filter=status_filter,
        owner_type=owner_type,
        limit=limit,
    )
    return [to_withdrawal_response(w) for w in rows]


@router.get("/orders", response_model=list[AdminOrderDetailResponse])
async def admin_list_orders(
    _admin: AuthAdminDep,
    session: DbSessionDep,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    merchant_id: Annotated[UUID | None, Query()] = None,
    trader_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[AdminOrderDetailResponse]:
    """List orders across the platform for admin oversight and search."""
    orders = await list_admin_orders(
        session,
        status_filter=status_filter,
        merchant_id=merchant_id,
        trader_id=trader_id,
        limit=limit,
    )
    return [to_admin_order_detail_response(o) for o in orders]


@router.get("/orders/{order_id}", response_model=AdminOrderDetailResponse)
async def admin_get_order(
    order_id: UUID,
    _admin: AuthAdminDep,
    session: DbSessionDep,
    settings: SettingsDep,
) -> AdminOrderDetailResponse:
    """Fetch order details with verified receipt presigned URL for admin oversight."""
    order, receipt_url = await get_admin_order(
        session, settings=settings, order_id=order_id
    )
    return to_admin_order_detail_response(order, receipt_url)


@router.get("/reports/pnl", response_model=PlatformPnlResponse)
async def read_platform_pnl(
    _admin: AuthAdminDep,
    session: DbSessionDep,
) -> PlatformPnlResponse:
    """Return MVP platform P&L report across settled orders and network withdrawal fees."""
    report = await get_platform_pnl_report(session)
    return PlatformPnlResponse(
        paid_orders_count=report.paid_orders_count,
        total_volume_rub=f"{report.total_volume_rub:.2f}",
        total_volume_usdt=f"{report.total_volume_usdt:.6f}",
        total_platform_fees_usdt=f"{report.total_platform_fees_usdt:.6f}",
        total_trader_spreads_usdt=f"{report.total_trader_spreads_usdt:.6f}",
        total_withdrawal_fees_usdt=f"{report.total_withdrawal_fees_usdt:.6f}",
        platform_fee_account_balance_usdt=f"{report.platform_fee_account_balance_usdt:.6f}",
    )


@router.get("/audit-logs", response_model=list[AuditLogResponse])
async def read_audit_logs(
    _admin: AuthAdminDep,
    session: DbSessionDep,
    order_id: Annotated[UUID | None, Query()] = None,
    trace_id: Annotated[str | None, Query()] = None,
    merchant_id: Annotated[UUID | None, Query()] = None,
    trader_id: Annotated[UUID | None, Query()] = None,
    action: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[AuditLogResponse]:
    """Query append-only audit logs."""
    rows = await list_audit_logs(
        session,
        order_id=order_id,
        trace_id=trace_id,
        merchant_id=merchant_id,
        trader_id=trader_id,
        action=action,
        limit=limit,
    )
    return [to_audit_log_response(row) for row in rows]


@router.post(
    "/merchants",
    response_model=AdminMerchantResponse,
    status_code=status.HTTP_201_CREATED,
)
async def admin_create_merchant(
    payload: AdminMerchantCreateRequest,
    _admin: AuthAdminDep,
    session: DbSessionDep,
) -> AdminMerchantResponse:
    """Register a new merchant with generated API credentials and platform fee rate."""
    merchant, api_secret = await create_merchant(
        session,
        name=payload.name,
        fee_rate=payload.fee_rate,
        is_active=payload.is_active,
    )
    return to_admin_merchant_response(merchant, api_secret=api_secret)


@router.get("/merchants", response_model=list[AdminMerchantResponse])
async def admin_list_merchants(
    _admin: AuthAdminDep,
    session: DbSessionDep,
    is_active: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AdminMerchantResponse]:
    """List registered merchants with optional active filter and pagination."""
    merchants = await list_merchants(
        session,
        is_active=is_active,
        limit=limit,
        offset=offset,
    )
    return [to_admin_merchant_response(m) for m in merchants]


@router.get("/merchants/{merchant_id}", response_model=AdminMerchantDetailResponse)
async def admin_get_merchant(
    merchant_id: UUID,
    _admin: AuthAdminDep,
    session: DbSessionDep,
) -> AdminMerchantDetailResponse:
    """Fetch merchant details with Available and Frozen USDT balances."""
    merchant, available, frozen = await get_admin_merchant(
        session, merchant_id=merchant_id
    )
    return to_admin_merchant_detail_response(merchant, available, frozen)


@router.patch("/merchants/{merchant_id}", response_model=AdminMerchantResponse)
async def admin_update_merchant(
    merchant_id: UUID,
    payload: AdminMerchantUpdateRequest,
    _admin: AuthAdminDep,
    session: DbSessionDep,
) -> AdminMerchantResponse:
    """Update merchant fee rate and/or active toggle."""
    merchant = await update_merchant_status(
        session,
        merchant_id=merchant_id,
        fee_rate=payload.fee_rate,
        is_active=payload.is_active,
    )
    return to_admin_merchant_response(merchant)


@router.post(
    "/merchants/{merchant_id}/deposit",
    response_model=AdminMerchantDepositResponse,
)
async def admin_deposit_merchant(
    merchant_id: UUID,
    payload: AdminMerchantDepositRequest,
    _admin: AuthAdminDep,
    session: DbSessionDep,
) -> AdminMerchantDepositResponse:
    """Credit USDT directly to merchant Available balance via double-entry ledger."""
    from p2p_api.db.models import AccountType

    new_balance = await deposit_owner_usdt(
        session,
        owner_type=OwnerType.MERCHANT,
        owner_id=merchant_id,
        account_type=AccountType.MERCHANT_AVAILABLE,
        amount_usdt=payload.amount_usdt,
        idempotency_key=payload.idempotency_key,
    )
    return AdminMerchantDepositResponse(
        merchant_id=merchant_id,
        amount_usdt=f"{payload.amount_usdt:.6f}",
        new_balance_usdt=f"{new_balance:.6f}",
    )


@router.post(
    "/traders",
    response_model=AdminTraderResponse,
    status_code=status.HTTP_201_CREATED,
)
async def admin_create_trader(
    payload: AdminTraderCreateRequest,
    _admin: AuthAdminDep,
    session: DbSessionDep,
) -> AdminTraderResponse:
    """Register a new trader with generated API key token and spread rate."""
    trader = await create_trader(
        session,
        name=payload.name,
        spread_rate=payload.spread_rate,
        telegram_chat_id=payload.telegram_chat_id,
    )
    return to_admin_trader_response(trader)


@router.get("/traders", response_model=list[AdminTraderResponse])
async def admin_list_traders(
    _admin: AuthAdminDep,
    session: DbSessionDep,
    is_online: Annotated[bool | None, Query()] = None,
    is_banned: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AdminTraderResponse]:
    """List traders with online and ban status filters."""
    traders = await list_traders(
        session,
        is_online=is_online,
        is_banned=is_banned,
        limit=limit,
        offset=offset,
    )
    return [to_admin_trader_response(t) for t in traders]


@router.get("/traders/{trader_id}", response_model=AdminTraderDetailResponse)
async def admin_get_trader(
    trader_id: UUID,
    _admin: AuthAdminDep,
    session: DbSessionDep,
) -> AdminTraderDetailResponse:
    """Fetch trader details with segmented USDT balances and active bank profile."""
    trader, available, frozen, insurance, bank_account = await get_admin_trader(
        session, trader_id=trader_id
    )
    return to_admin_trader_detail_response(
        trader, available, frozen, insurance, bank_account
    )


@router.post("/traders/{trader_id}/ban", response_model=AdminTraderResponse)
async def admin_ban_trader(
    trader_id: UUID,
    _admin: AuthAdminDep,
    session: DbSessionDep,
) -> AdminTraderResponse:
    """Ban trader and mark them offline."""
    trader = await update_trader_ban_status(
        session, trader_id=trader_id, is_banned=True
    )
    return to_admin_trader_response(trader)


@router.post("/traders/{trader_id}/unban", response_model=AdminTraderResponse)
async def admin_unban_trader(
    trader_id: UUID,
    _admin: AuthAdminDep,
    session: DbSessionDep,
) -> AdminTraderResponse:
    """Unban trader."""
    trader = await update_trader_ban_status(
        session, trader_id=trader_id, is_banned=False
    )
    return to_admin_trader_response(trader)


@router.get("/blockchain/energy/status", response_model=TronEnergyStatusResponse)
async def admin_get_tron_energy_status(
    _admin: AuthAdminDep,
    settings: SettingsDep,
    redis_client: RedisDep,
) -> TronEnergyStatusResponse:
    """Return Tron Energy, Bandwidth, TRX balance and Fee Station savings metrics."""
    service = TronFeeStationService(settings, redis_client=redis_client)
    hot_wallet = settings.tron_hot_wallet_address
    resources = await service.get_account_resources(hot_wallet) if hot_wallet else None
    savings_std = service.get_savings_estimate(DEFAULT_TRC20_ENERGY_REQUIRED)
    savings_new = service.get_savings_estimate(DEFAULT_TRC20_ENERGY_NEW_ACCOUNT)

    return TronEnergyStatusResponse(
        hot_wallet_address=hot_wallet,
        fee_station_enabled=settings.tron_fee_station_enabled,
        provider=settings.tron_fee_station_provider,
        energy_limit=resources.energy_limit if resources else 0,
        energy_used=resources.energy_used if resources else 0,
        energy_available=resources.energy_available if resources else 0,
        bandwidth_limit=resources.bandwidth_limit if resources else 0,
        bandwidth_used=resources.bandwidth_used if resources else 0,
        bandwidth_available=resources.bandwidth_available if resources else 0,
        trx_balance=f"{resources.trx_balance:.6f}" if resources else "0.000000",
        standard_transfer_energy_needed=DEFAULT_TRC20_ENERGY_REQUIRED,
        new_account_transfer_energy_needed=DEFAULT_TRC20_ENERGY_NEW_ACCOUNT,
        savings_estimate_standard={
            "energy_units": str(savings_std.energy_units),
            "burn_trx": f"{savings_std.burn_trx:.6f}",
            "rent_trx": f"{savings_std.rent_trx:.6f}",
            "savings_trx": f"{savings_std.savings_trx:.6f}",
            "savings_percent": f"{savings_std.savings_percent:.2f}%",
        },
        savings_estimate_new_account={
            "energy_units": str(savings_new.energy_units),
            "burn_trx": f"{savings_new.burn_trx:.6f}",
            "rent_trx": f"{savings_new.rent_trx:.6f}",
            "savings_trx": f"{savings_new.savings_trx:.6f}",
            "savings_percent": f"{savings_new.savings_percent:.2f}%",
        },
    )


@router.post("/blockchain/energy/rent", response_model=TronEnergyRentResponse)
async def admin_rent_tron_energy(
    payload: TronEnergyRentRequest,
    _admin: AuthAdminDep,
    settings: SettingsDep,
    redis_client: RedisDep,
) -> TronEnergyRentResponse:
    """Rent Tron Energy via Fee Station for an address."""
    service = TronFeeStationService(settings, redis_client=redis_client)
    order = await service.rent_energy(
        recipient_address=payload.recipient_address,
        energy_amount=payload.energy_amount,
        duration_hours=payload.duration_hours,
    )
    return TronEnergyRentResponse(
        rental_id=order.rental_id,
        provider=order.provider,
        recipient_address=order.recipient_address,
        energy_amount=order.energy_amount,
        duration_hours=order.duration_hours,
        cost_trx=f"{order.cost_trx:.6f}",
        status=order.status,
        tx_hash=order.tx_hash,
    )

"""Merchant Portal API v1 endpoints (analytics, order registry, balances, 2FA, withdrawals)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status
from p2p_domain.enums import OrderStatus, OwnerType
from p2p_domain.exceptions import InvalidPayloadError
from pydantic import ValidationError

from p2p_api.api.deps import AuthMerchantDep, DbSessionDep, SettingsDep
from p2p_api.api.schemas import (
    MerchantAnalyticsResponse,
    MerchantBalancesResponse,
    MerchantProfileResponse,
    OrderStatusResponse,
    PeriodAnalyticsResponse,
    SetupTotpResponse,
    WhitelistAddressRequest,
    WhitelistAddressResponse,
    WithdrawalCreateRequest,
    WithdrawalResponse,
)
from p2p_api.api.v1._mappers import to_withdrawal_response
from p2p_api.services.finance_ops import (
    configure_whitelist_address,
    list_owner_withdrawals,
    request_withdrawal,
    setup_owner_totp,
)
from p2p_api.services.merchant_portal import (
    get_merchant_analytics,
    get_merchant_balances,
    list_merchant_orders,
)
from p2p_api.services.orders import get_merchant_order

router = APIRouter(prefix="/v1/merchant", tags=["merchant-portal"])


@router.get("/profile", response_model=MerchantProfileResponse)
async def read_merchant_profile(
    auth: AuthMerchantDep,
    session: DbSessionDep,
) -> MerchantProfileResponse:
    """Return merchant profile, settings, 2FA status, and segmented USDT balances."""
    balances = await get_merchant_balances(session, merchant_id=auth.merchant.id)
    return MerchantProfileResponse(
        merchant_id=auth.merchant.id,
        name=auth.merchant.name,
        fee_rate=f"{auth.merchant.fee_rate:.6f}",
        is_active=auth.merchant.is_active,
        available_usdt=f"{balances.available_usdt:.6f}",
        frozen_usdt=f"{balances.frozen_usdt:.6f}",
        whitelist_address=auth.merchant.whitelist_address,
        whitelist_unlock_at=auth.merchant.whitelist_unlock_at,
        has_totp_enabled=auth.merchant.totp_secret is not None,
    )


@router.get("/balances", response_model=MerchantBalancesResponse)
async def read_merchant_balances(
    auth: AuthMerchantDep,
    session: DbSessionDep,
) -> MerchantBalancesResponse:
    """Return merchant available and frozen USDT balances."""
    balances = await get_merchant_balances(session, merchant_id=auth.merchant.id)
    return MerchantBalancesResponse(
        available_usdt=f"{balances.available_usdt:.6f}",
        frozen_usdt=f"{balances.frozen_usdt:.6f}",
    )


@router.get("/analytics", response_model=MerchantAnalyticsResponse)
async def read_merchant_analytics(
    auth: AuthMerchantDep,
    session: DbSessionDep,
) -> MerchantAnalyticsResponse:
    """Return daily and monthly conversion and turnover counters ([MVP])."""
    stats = await get_merchant_analytics(session, merchant_id=auth.merchant.id)
    return MerchantAnalyticsResponse(
        daily=PeriodAnalyticsResponse(
            total_orders=stats.daily.total_orders,
            paid_orders=stats.daily.paid_orders,
            conversion_rate=f"{stats.daily.conversion_rate:.6f}",
            turnover_rub=f"{stats.daily.turnover_rub:.2f}",
            turnover_usdt=f"{stats.daily.turnover_usdt:.6f}",
        ),
        monthly=PeriodAnalyticsResponse(
            total_orders=stats.monthly.total_orders,
            paid_orders=stats.monthly.paid_orders,
            conversion_rate=f"{stats.monthly.conversion_rate:.6f}",
            turnover_rub=f"{stats.monthly.turnover_rub:.2f}",
            turnover_usdt=f"{stats.monthly.turnover_usdt:.6f}",
        ),
    )


@router.get("/orders", response_model=list[OrderStatusResponse])
async def search_merchant_orders(
    auth: AuthMerchantDep,
    session: DbSessionDep,
    settings: SettingsDep,
    status_filter: Annotated[OrderStatus | None, Query(alias="status")] = None,
    query_id: Annotated[str | None, Query(alias="q")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[OrderStatusResponse]:
    """Search merchant's order registry with presigned PDF receipt URLs for paid orders."""
    orders = await list_merchant_orders(
        session,
        merchant_id=auth.merchant.id,
        status_filter=status_filter,
        query_id=query_id,
        limit=limit,
    )
    results: list[OrderStatusResponse] = []
    for order in orders:
        _, receipt_url = await get_merchant_order(
            session,
            settings=settings,
            merchant=auth.merchant,
            order_id=order.id,
        )
        results.append(
            OrderStatusResponse(
                order_id=order.id,
                merchant_order_id=order.merchant_order_id,
                status=order.status,
                amount_rub=f"{order.amount_rub:.2f}",
                amount_usdt=f"{order.amount_usdt:.6f}",
                rate_locked=f"{order.rate_locked:.6f}",
                receipt_url=receipt_url,
                updated_at=order.updated_at,
            )
        )
    return results


@router.get("/orders/{order_id}", response_model=OrderStatusResponse)
async def read_merchant_order_by_id(
    order_id: UUID,
    auth: AuthMerchantDep,
    session: DbSessionDep,
    settings: SettingsDep,
) -> OrderStatusResponse:
    """Return status and financial details for a merchant order from the portal."""
    order, receipt_url = await get_merchant_order(
        session,
        settings=settings,
        merchant=auth.merchant,
        order_id=order_id,
    )
    return OrderStatusResponse(
        order_id=order.id,
        merchant_order_id=order.merchant_order_id,
        status=order.status,
        amount_rub=f"{order.amount_rub:.2f}",
        amount_usdt=f"{order.amount_usdt:.6f}",
        rate_locked=f"{order.rate_locked:.6f}",
        receipt_url=receipt_url,
        updated_at=order.updated_at,
    )


@router.post("/security/2fa/setup", response_model=SetupTotpResponse)
async def setup_merchant_2fa(
    auth: AuthMerchantDep,
    session: DbSessionDep,
) -> SetupTotpResponse:
    """Generate and bind a 2FA TOTP secret for the merchant."""
    secret, uri = await setup_owner_totp(
        session,
        owner_type=OwnerType.MERCHANT,
        owner_id=auth.merchant.id,
    )
    return SetupTotpResponse(secret=secret, provisioning_uri=uri)


@router.post("/security/whitelist", response_model=WhitelistAddressResponse)
async def update_merchant_whitelist(
    auth: AuthMerchantDep,
    session: DbSessionDep,
    settings: SettingsDep,
) -> WhitelistAddressResponse:
    """Update merchant withdrawal whitelist address with 2FA and 24h security lock."""
    try:
        payload = WhitelistAddressRequest.model_validate_json(auth.raw_body)
    except ValidationError as exc:
        raise InvalidPayloadError(str(exc)) from exc

    unlock_at = await configure_whitelist_address(
        session,
        settings=settings,
        owner_type=OwnerType.MERCHANT,
        owner_id=auth.merchant.id,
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
async def create_merchant_withdrawal(
    auth: AuthMerchantDep,
    session: DbSessionDep,
    settings: SettingsDep,
) -> WithdrawalResponse:
    """Request a USDT withdrawal for the merchant."""
    try:
        payload = WithdrawalCreateRequest.model_validate_json(auth.raw_body)
    except ValidationError as exc:
        raise InvalidPayloadError(str(exc)) from exc

    withdrawal = await request_withdrawal(
        session,
        settings=settings,
        owner_type=OwnerType.MERCHANT,
        owner_id=auth.merchant.id,
        target_address=payload.target_address,
        amount_usdt=payload.amount_usdt,
        totp_code=payload.totp_code,
    )
    return to_withdrawal_response(withdrawal)


@router.get("/withdrawals", response_model=list[WithdrawalResponse])
async def get_merchant_withdrawals(
    auth: AuthMerchantDep,
    session: DbSessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[WithdrawalResponse]:
    """List merchant's recent withdrawals."""
    rows = await list_owner_withdrawals(
        session,
        owner_type=OwnerType.MERCHANT,
        owner_id=auth.merchant.id,
        limit=limit,
    )
    return [to_withdrawal_response(w) for w in rows]

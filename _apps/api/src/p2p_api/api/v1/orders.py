"""Merchant Gateway API v1 endpoints (docs/API_CONTRACTS.md)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Response, status
from pydantic import ValidationError

from p2p_api.api.deps import AuthMerchantDep, DbSessionDep, RedisDep, SettingsDep
from p2p_api.api.schemas import (
    CreateOrderRequest,
    CreateOrderResponse,
    OpenDisputeRequest,
    OpenDisputeResponse,
    OrderStatusResponse,
)
from p2p_api.core.exceptions import InvalidPayloadError
from p2p_api.services.orders import (
    create_order,
    get_merchant_order,
    open_merchant_dispute,
)
from p2p_api.tasks.webhooks import enqueue_order_webhook

router = APIRouter(prefix="/v1/orders", tags=["merchant-orders"])


@router.post(
    "/create",
    response_model=CreateOrderResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_merchant_order(
    response: Response,
    auth: AuthMerchantDep,
    session: DbSessionDep,
    redis_client: RedisDep,
    settings: SettingsDep,
) -> CreateOrderResponse:
    """Create a QR payment order or return existing order on idempotent replay."""
    try:
        payload = CreateOrderRequest.model_validate_json(auth.raw_body)
    except ValidationError as exc:
        raise InvalidPayloadError(str(exc)) from exc

    order, created = await create_order(
        session,
        redis_client=redis_client,
        settings=settings,
        merchant=auth.merchant,
        merchant_order_id=payload.merchant_order_id,
        amount_rub=payload.amount_rub,
        qr_payload=payload.qr_payload,
        webhook_url=str(payload.webhook_url),
    )

    if not created:
        response.status_code = status.HTTP_200_OK
    else:
        enqueue_order_webhook(
            webhook_url=order.webhook_url,
            merchant_id=str(auth.merchant.id),
            merchant_secret=auth.merchant.api_secret,
            order_id=str(order.id),
            merchant_order_id=order.merchant_order_id,
            status=order.status,
            amount_rub=f"{order.amount_rub:.2f}",
            amount_usdt=f"{order.amount_usdt:.6f}",
            rate_locked=f"{order.rate_locked:.6f}",
        )

    return CreateOrderResponse(
        order_id=order.id,
        merchant_order_id=order.merchant_order_id,
        status=order.status,
        amount_rub=f"{order.amount_rub:.2f}",
        amount_usdt=f"{order.amount_usdt:.6f}",
        rate_locked=f"{order.rate_locked:.6f}",
        expires_at=order.expires_at,
    )


@router.get("/{order_id}", response_model=OrderStatusResponse)
async def get_order_status(
    order_id: UUID,
    auth: AuthMerchantDep,
    session: DbSessionDep,
    settings: SettingsDep,
) -> OrderStatusResponse:
    """Return current status and financial details for a merchant order."""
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


@router.post(
    "/{order_id}/dispute",
    response_model=OpenDisputeResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_order_dispute(
    order_id: UUID,
    response: Response,
    auth: AuthMerchantDep,
    session: DbSessionDep,
) -> OpenDisputeResponse:
    """Open an appeal/dispute for a paid or trader-assigned expired order."""
    try:
        payload = OpenDisputeRequest.model_validate_json(auth.raw_body)
    except ValidationError as exc:
        raise InvalidPayloadError(str(exc)) from exc

    dispute, order, created = await open_merchant_dispute(
        session,
        merchant=auth.merchant,
        order_id=order_id,
        reason=payload.reason,
        evidence_url=str(payload.evidence_url) if payload.evidence_url else None,
        comment=payload.comment,
    )

    if not created:
        response.status_code = status.HTTP_200_OK
    else:
        enqueue_order_webhook(
            webhook_url=order.webhook_url,
            merchant_id=str(auth.merchant.id),
            merchant_secret=auth.merchant.api_secret,
            order_id=str(order.id),
            merchant_order_id=order.merchant_order_id,
            status=order.status,
            amount_rub=f"{order.amount_rub:.2f}",
            amount_usdt=f"{order.amount_usdt:.6f}",
            rate_locked=f"{order.rate_locked:.6f}",
        )

    return OpenDisputeResponse(
        dispute_id=dispute.id,
        order_id=order.id,
        status=order.status,
        reason=dispute.reason,
        evidence_url=dispute.evidence_url,
        created_at=dispute.created_at,
    )

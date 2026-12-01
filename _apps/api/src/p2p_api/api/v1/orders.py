"""Merchant Gateway API v1 endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from p2p_domain.exceptions import InvalidPayloadError
from pydantic import ValidationError

from p2p_api.api.deps import AuthMerchantDep, DbSessionDep, RedisDep, SettingsDep
from p2p_api.api.schemas import (
    CreateOrderRequest,
    CreateOrderResponse,
    DisputeMessageCreateRequest,
    DisputeMessageResponse,
    OpenDisputeRequest,
    OpenDisputeResponse,
    OrderStatusResponse,
)
from p2p_api.core.rate_limit import check_order_create_rate_limit
from p2p_api.db.models import OwnerType
from p2p_api.services.orders import (
    add_dispute_message,
    create_order,
    get_merchant_order,
    list_dispute_messages,
    open_merchant_dispute,
)
from p2p_api.tasks.webhooks import enqueue_order_webhook

router = APIRouter(prefix="/v1/orders", tags=["merchant-orders"])


@router.post(
    "/create",
    response_model=CreateOrderResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(check_order_create_rate_limit)],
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
    elif order.webhook_url:
        enqueue_order_webhook(
            webhook_url=order.webhook_url,
            merchant_id=str(auth.merchant.id),
            merchant_secret=auth.merchant.api_secret,
            order_id=str(order.id),
            merchant_order_id=order.merchant_order_id or "",
            status=order.status,
            amount_rub=f"{order.amount_rub:.2f}",
            amount_usdt=f"{order.amount_usdt:.6f}",
            rate_locked=f"{order.rate_locked:.6f}",
        )

    return CreateOrderResponse(
        order_id=order.id,
        merchant_order_id=order.merchant_order_id or "",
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
        merchant_order_id=order.merchant_order_id or "",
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
    settings: SettingsDep,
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
        settings=settings,
    )

    if not created:
        response.status_code = status.HTTP_200_OK
    elif order.webhook_url:
        enqueue_order_webhook(
            webhook_url=order.webhook_url,
            merchant_id=str(auth.merchant.id),
            merchant_secret=auth.merchant.api_secret,
            order_id=str(order.id),
            merchant_order_id=order.merchant_order_id or "",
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


@router.post(
    "/{order_id}/dispute/messages",
    response_model=DisputeMessageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def post_merchant_dispute_message(
    order_id: UUID,
    auth: AuthMerchantDep,
    session: DbSessionDep,
    settings: SettingsDep,
) -> DisputeMessageResponse:
    """Append a merchant comment to an active dispute thread."""
    try:
        payload = DisputeMessageCreateRequest.model_validate_json(auth.raw_body)
    except ValidationError as exc:
        raise InvalidPayloadError(str(exc)) from exc

    msg = await add_dispute_message(
        session,
        settings=settings,
        order_id=order_id,
        sender_type=OwnerType.MERCHANT.value,
        sender_id=str(auth.merchant.id),
        message=payload.message,
        merchant_id=auth.merchant.id,
    )
    return DisputeMessageResponse(
        message_id=msg.id,
        dispute_id=msg.dispute_id,
        sender_type=msg.sender_type,
        sender_id=msg.sender_id,
        message=msg.message,
        attachment_storage_key=msg.attachment_storage_key,
        created_at=msg.created_at,
    )


@router.get(
    "/{order_id}/dispute/messages",
    response_model=list[DisputeMessageResponse],
)
async def get_merchant_dispute_messages(
    order_id: UUID,
    auth: AuthMerchantDep,
    session: DbSessionDep,
) -> list[DisputeMessageResponse]:
    """Fetch all messages from an order dispute thread for the merchant."""
    messages = await list_dispute_messages(
        session,
        order_id=order_id,
        merchant_id=auth.merchant.id,
    )
    return [
        DisputeMessageResponse(
            message_id=m.id,
            dispute_id=m.dispute_id,
            sender_type=m.sender_type,
            sender_id=m.sender_id,
            message=m.message,
            attachment_storage_key=m.attachment_storage_key,
            created_at=m.created_at,
        )
        for m in messages
    ]

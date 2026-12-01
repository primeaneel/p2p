"""User Orders and Quotes API v1 endpoints."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, status
from p2p_domain.enums import OrderStatus
from p2p_domain.exceptions import InvalidPayloadError
from p2p_domain.qr import parse_and_validate_qr

from p2p_api.api.deps import AuthUserDep, DbSessionDep, RedisDep, SettingsDep
from p2p_api.api.schemas import (
    CreateUserOrderRequest,
    DisputeMessageCreateRequest,
    DisputeMessageResponse,
    EstimateOrderRequest,
    EstimateOrderResponse,
    ParseQrRequest,
    ParseQrResponse,
    UserOpenDisputeRequest,
    UserOpenDisputeResponse,
    UserOrderCancelResponse,
    UserOrderDetailResponse,
)
from p2p_api.core.rate_limit import check_order_create_rate_limit
from p2p_api.db.models import Order
from p2p_api.services.cache import (
    build_cache_key,
    get_cached_json,
    set_cached_json,
)
from p2p_api.services.rate_provider import RateProvider
from p2p_api.services.user_orders import (
    add_dispute_message,
    cancel_user_order,
    compute_qr_hash,
    create_user_order,
    estimate_user_order,
    get_order_dispute,
    get_user_order,
    list_dispute_messages,
    list_user_orders,
    open_user_dispute,
)

router = APIRouter(prefix="/v1/user/orders", tags=["user"])


def _to_user_order_detail_response(
    order: Order, receipt_url: str | None = None
) -> UserOrderDetailResponse:
    fee = order.platform_fee_usdt
    total = order.amount_usdt + fee
    return UserOrderDetailResponse(
        order_id=order.id,
        status=order.status,
        amount_rub=f"{order.amount_rub:.2f}",
        rate_locked=f"{order.rate_locked:.6f}",
        amount_usdt=f"{order.amount_usdt:.6f}",
        service_fee_usdt=f"{fee:.6f}",
        total_user_usdt=f"{total:.6f}",
        qr_payload=order.qr_payload,
        receipt_url=receipt_url,
        expires_at=order.expires_at,
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


@router.post("/parse-qr", response_model=ParseQrResponse)
async def parse_qr(
    body: ParseQrRequest,
    _user: AuthUserDep,
) -> ParseQrResponse:
    """Parse QR payload string (NSPK SBP URL or GOST ST00012) and extract payment parameters."""
    parsed = parse_and_validate_qr(body.qr_payload)
    qr_hash = compute_qr_hash(body.qr_payload)
    rub_str = f"{parsed.amount_rub:.2f}" if parsed.amount_rub is not None else None
    return ParseQrResponse(
        qr_payload=parsed.normalized_payload,
        qr_hash=qr_hash,
        amount_rub=rub_str,
        merchant_name=parsed.merchant_name,
        account_number=parsed.account_number,
        bank_name=parsed.bank_name,
        payment_purpose=parsed.payment_purpose,
    )


@router.post("/estimate", response_model=EstimateOrderResponse)
@router.post("/quote", response_model=EstimateOrderResponse)
async def estimate_order(
    body: EstimateOrderRequest,
    redis_client: RedisDep,
    settings: SettingsDep,
    _user: AuthUserDep,
) -> EstimateOrderResponse:
    """Calculate locked rate, order USDT, service fee, and total USDT required from user with short-lived caching."""
    cache_key = build_cache_key("quote", f"{body.amount_rub:.2f}")
    cached = await get_cached_json(redis_client, cache_key)
    if cached is not None:
        return EstimateOrderResponse.model_validate(cached)

    provider = RateProvider(settings, redis_client)
    rate, order_usdt, fee_usdt, total_usdt = await estimate_user_order(
        body.amount_rub, rate_provider=provider
    )
    response = EstimateOrderResponse(
        amount_rub=f"{body.amount_rub:.2f}",
        rate_locked=f"{rate:.6f}",
        order_usdt=f"{order_usdt:.6f}",
        service_fee_usdt=f"{fee_usdt:.6f}",
        total_user_usdt=f"{total_usdt:.6f}",
        expires_in_seconds=900,
    )
    await set_cached_json(
        redis_client,
        cache_key,
        response.model_dump(),
        ttl_seconds=settings.rate_cache_ttl_seconds,
    )
    return response


@router.post(
    "",
    response_model=UserOrderDetailResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(check_order_create_rate_limit)],
)
@router.post(
    "/create",
    response_model=UserOrderDetailResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(check_order_create_rate_limit)],
)
async def create_order_endpoint(
    body: CreateUserOrderRequest,
    user: AuthUserDep,
    session: DbSessionDep,
    redis_client: RedisDep,
    settings: SettingsDep,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> UserOrderDetailResponse:
    """Create a new QR payment order with double-entry hold on user's available balance."""
    if not idempotency_key or not idempotency_key.strip():
        raise InvalidPayloadError("Missing required Idempotency-Key header")

    provider = RateProvider(settings, redis_client)
    order = await create_user_order(
        session,
        user=user,
        qr_payload=body.qr_payload,
        amount_rub=body.amount_rub,
        rate_provider=provider,
        settings=settings,
        idempotency_key=idempotency_key.strip(),
        redis_client=redis_client,
    )
    return _to_user_order_detail_response(order)


@router.get("/{order_id}", response_model=UserOrderDetailResponse)
async def get_order_endpoint(
    order_id: UUID,
    user: AuthUserDep,
    session: DbSessionDep,
    settings: SettingsDep,
) -> UserOrderDetailResponse:
    """Return status, countdown timer, and presigned receipt URL for a user's order."""
    order, receipt_url = await get_user_order(
        session, user_id=user.id, order_id=order_id, settings=settings
    )
    return _to_user_order_detail_response(order, receipt_url)


@router.post("/{order_id}/cancel", response_model=UserOrderCancelResponse)
async def cancel_order_endpoint(
    order_id: UUID,
    user: AuthUserDep,
    session: DbSessionDep,
) -> UserOrderCancelResponse:
    """Cancel order before trader assignment and unfreeze held USDT funds."""
    order = await cancel_user_order(session, user_id=user.id, order_id=order_id)
    return UserOrderCancelResponse(
        order_id=order.id,
        status=order.status,
        message="Order successfully canceled and funds unfrozen",
    )


@router.post("/{order_id}/dispute", response_model=UserOpenDisputeResponse)
async def dispute_order_endpoint(
    order_id: UUID,
    body: UserOpenDisputeRequest,
    user: AuthUserDep,
    session: DbSessionDep,
) -> UserOpenDisputeResponse:
    """Open an arbitration dispute on an order in progress or paid."""
    dispute, order = await open_user_dispute(
        session, user_id=user.id, order_id=order_id, reason=body.reason
    )
    return UserOpenDisputeResponse(
        dispute_id=dispute.id,
        order_id=order.id,
        status=order.status,
        message="Dispute successfully opened and queued for admin arbitration",
    )


@router.get("", response_model=list[UserOrderDetailResponse])
async def list_orders_endpoint(
    user: AuthUserDep,
    session: DbSessionDep,
    status_filter: Annotated[OrderStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[UserOrderDetailResponse]:
    """List orders belonging to the authenticated user."""
    orders = await list_user_orders(
        session, user_id=user.id, status_filter=status_filter, limit=limit
    )
    return [_to_user_order_detail_response(o) for o in orders]


@router.post(
    "/{order_id}/dispute/messages",
    response_model=DisputeMessageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def post_user_dispute_message(
    order_id: UUID,
    body: DisputeMessageCreateRequest,
    user: AuthUserDep,
    session: DbSessionDep,
) -> DisputeMessageResponse:
    """Send a message/comment in an active order dispute thread."""
    dispute = await get_order_dispute(session, order_id=order_id)
    msg = await add_dispute_message(
        session,
        dispute_id=dispute.id,
        sender_type="user",
        sender_id=str(user.id),
        message=body.message,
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
async def get_user_dispute_messages(
    order_id: UUID,
    _user: AuthUserDep,
    session: DbSessionDep,
) -> list[DisputeMessageResponse]:
    """Retrieve messages in an active order dispute thread."""
    dispute = await get_order_dispute(session, order_id=order_id)
    messages = await list_dispute_messages(session, dispute_id=dispute.id)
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


orders_router = APIRouter(prefix="/v1/orders", tags=["user"])
orders_router.add_api_route(
    "/quote",
    estimate_order,
    methods=["POST"],
    response_model=EstimateOrderResponse,
    summary="Estimate quote for order without creating it",
)
orders_router.add_api_route(
    "",
    create_order_endpoint,
    methods=["POST"],
    response_model=UserOrderDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new user order",
)
orders_router.add_api_route(
    "",
    list_orders_endpoint,
    methods=["GET"],
    response_model=list[UserOrderDetailResponse],
    summary="List authenticated user orders",
)
orders_router.add_api_route(
    "/{order_id}/cancel",
    cancel_order_endpoint,
    methods=["POST"],
    response_model=UserOrderCancelResponse,
    summary="Cancel order before trader assigns",
)

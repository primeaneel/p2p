"""Shared ORM-to-schema response mappers for v1 API routers."""

from __future__ import annotations

from p2p_api.api.schemas import (
    AdminOrderDetailResponse,
    AuditLogResponse,
    DisputeMessageResponse,
    TraderOrderSummaryResponse,
    WebhookDeliveryResponse,
    WithdrawalResponse,
)
from p2p_api.db.models import (
    AuditLog,
    DisputeMessage,
    Order,
    WebhookDelivery,
    Withdrawal,
)


def to_trader_order_summary(order: Order) -> TraderOrderSummaryResponse:
    return TraderOrderSummaryResponse(
        order_id=order.id,
        status=order.status,
        amount_rub=f"{order.amount_rub:.2f}",
        amount_usdt=f"{order.amount_usdt:.6f}",
        rate_locked=f"{order.rate_locked:.6f}",
        trader_spread_usdt=f"{order.trader_spread_usdt:.6f}",
        qr_payload=order.qr_payload,
        accepted_at=order.accepted_at,
        expires_at=order.expires_at,
        receipt_buffer_until=order.receipt_buffer_until,
    )


def to_withdrawal_response(withdrawal: Withdrawal) -> WithdrawalResponse:
    return WithdrawalResponse(
        withdrawal_id=withdrawal.id,
        owner_type=withdrawal.owner_type,
        owner_id=withdrawal.owner_id,
        target_address=withdrawal.target_address,
        amount_usdt=f"{withdrawal.amount_usdt:.6f}",
        network_fee_usdt=f"{withdrawal.network_fee_usdt:.6f}",
        status=withdrawal.status,
        tx_hash=withdrawal.tx_hash,
        failure_reason=withdrawal.failure_reason,
        created_at=withdrawal.created_at,
        completed_at=withdrawal.completed_at,
    )


def to_dispute_message_response(msg: DisputeMessage) -> DisputeMessageResponse:
    return DisputeMessageResponse(
        message_id=msg.id,
        dispute_id=msg.dispute_id,
        sender_type=msg.sender_type,
        sender_id=msg.sender_id,
        message=msg.message,
        attachment_storage_key=msg.attachment_storage_key,
        created_at=msg.created_at,
    )


def to_audit_log_response(entry: AuditLog) -> AuditLogResponse:
    return AuditLogResponse(
        audit_id=entry.id,
        actor_type=entry.actor_type,
        actor_id=entry.actor_id,
        action=entry.action,
        trace_id=entry.trace_id,
        order_id=entry.order_id,
        merchant_id=entry.merchant_id,
        trader_id=entry.trader_id,
        payload_sanitized=entry.payload_sanitized,
        created_at=entry.created_at,
    )


def to_webhook_delivery_response(
    delivery: WebhookDelivery,
) -> WebhookDeliveryResponse:
    return WebhookDeliveryResponse(
        delivery_id=delivery.id,
        event_id=delivery.event_id,
        event_type=delivery.event_type,
        status=delivery.status,
        webhook_url=delivery.webhook_url,
        response_status_code=delivery.response_status_code,
        attempt=delivery.attempt,
        is_success=delivery.is_success,
        error_message=delivery.error_message,
        created_at=delivery.created_at,
    )


def to_admin_order_detail_response(
    order: Order, receipt_url: str | None = None
) -> AdminOrderDetailResponse:
    return AdminOrderDetailResponse(
        order_id=order.id,
        merchant_id=order.merchant_id,
        merchant_order_id=order.merchant_order_id,
        trader_id=order.trader_id,
        status=order.status,
        amount_rub=f"{order.amount_rub:.2f}",
        amount_usdt=f"{order.amount_usdt:.6f}",
        rate_locked=f"{order.rate_locked:.6f}",
        platform_fee_usdt=f"{order.platform_fee_usdt:.6f}",
        trader_spread_usdt=f"{order.trader_spread_usdt:.6f}",
        qr_payload=order.qr_payload,
        webhook_url=order.webhook_url,
        accepted_at=order.accepted_at,
        expires_at=order.expires_at,
        receipt_url=receipt_url,
        created_at=order.created_at,
        updated_at=order.updated_at,
    )

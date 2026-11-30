"""Shared ORM-to-schema response mappers for v1 API routers."""

from __future__ import annotations

from decimal import Decimal

from p2p_domain.enums import OrderStatus

from p2p_api.api.schemas import (
    AdminMerchantDetailResponse,
    AdminMerchantResponse,
    AdminOrderDetailResponse,
    AdminTraderDetailResponse,
    AdminTraderResponse,
    AuditLogResponse,
    DisputeMessageResponse,
    TraderBankProfileResponse,
    TraderOrderSummaryResponse,
    WebhookDeliveryResponse,
    WithdrawalResponse,
)
from p2p_api.db.models import (
    AuditLog,
    DisputeMessage,
    Merchant,
    Order,
    Trader,
    TraderBankAccount,
    WebhookDelivery,
    Withdrawal,
)


def to_trader_order_summary(order: Order) -> TraderOrderSummaryResponse:
    """Map Order ORM model to TraderOrderSummaryResponse schema.

    In the pool (status == 'created'), qr_payload is masked as empty string per docs/API_CONTRACTS.md.
    """
    is_pool = order.status == OrderStatus.CREATED.value
    return TraderOrderSummaryResponse(
        order_id=order.id,
        status=order.status,
        amount_rub=f"{order.amount_rub:.2f}",
        amount_usdt=f"{order.amount_usdt:.6f}",
        rate_locked=f"{order.rate_locked:.6f}",
        trader_spread_usdt=f"{order.trader_spread_usdt:.6f}",
        qr_payload="" if is_pool else order.qr_payload,
        accepted_at=order.accepted_at,
        expires_at=order.expires_at,
        receipt_buffer_until=order.receipt_buffer_until,
    )


def to_withdrawal_response(withdrawal: Withdrawal) -> WithdrawalResponse:
    """Map Withdrawal ORM model to WithdrawalResponse schema."""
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
    """Map DisputeMessage ORM model to DisputeMessageResponse schema."""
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
    """Map AuditLog ORM model to AuditLogResponse schema."""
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
    """Map WebhookDelivery ORM model to WebhookDeliveryResponse schema."""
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
    """Map Order ORM model and receipt URL to AdminOrderDetailResponse schema."""
    return AdminOrderDetailResponse(
        order_id=order.id,
        user_id=order.user_id,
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


def to_admin_merchant_response(
    merchant: Merchant, api_secret: str | None = None
) -> AdminMerchantResponse:
    """Map Merchant ORM model to AdminMerchantResponse schema."""
    return AdminMerchantResponse(
        id=merchant.id,
        name=merchant.name,
        api_key=merchant.api_key,
        fee_rate=f"{merchant.fee_rate:.6f}",
        is_active=merchant.is_active,
        totp_enabled=merchant.totp_secret is not None,
        created_at=merchant.created_at,
        api_secret=api_secret,
    )


def to_admin_merchant_detail_response(
    merchant: Merchant,
    available_usdt: Decimal,
    frozen_usdt: Decimal,
) -> AdminMerchantDetailResponse:
    """Map Merchant ORM model and ledger balances to AdminMerchantDetailResponse schema."""
    return AdminMerchantDetailResponse(
        id=merchant.id,
        name=merchant.name,
        api_key=merchant.api_key,
        fee_rate=f"{merchant.fee_rate:.6f}",
        is_active=merchant.is_active,
        totp_enabled=merchant.totp_secret is not None,
        available_usdt=f"{available_usdt:.6f}",
        frozen_usdt=f"{frozen_usdt:.6f}",
        whitelist_address=merchant.whitelist_address,
        whitelist_unlock_at=merchant.whitelist_unlock_at,
        created_at=merchant.created_at,
    )


def to_admin_trader_response(trader: Trader) -> AdminTraderResponse:
    """Map Trader ORM model to AdminTraderResponse schema."""
    return AdminTraderResponse(
        id=trader.id,
        name=trader.name,
        api_key=trader.api_key or "",
        spread_rate=f"{trader.spread_rate:.6f}",
        is_online=trader.is_online,
        is_banned=trader.is_banned,
        telegram_chat_id=trader.telegram_chat_id,
        created_at=trader.created_at,
    )


def to_admin_trader_detail_response(
    trader: Trader,
    available_usdt: Decimal,
    frozen_usdt: Decimal,
    insurance_usdt: Decimal,
    bank_account: TraderBankAccount | None = None,
) -> AdminTraderDetailResponse:
    """Map Trader ORM model, segmented balances, and bank account to AdminTraderDetailResponse schema."""
    bank_resp = (
        TraderBankProfileResponse(
            bank_account_id=bank_account.id,
            bank_name=bank_account.bank_name,
            account_label=bank_account.account_label,
            daily_limit_rub=f"{bank_account.daily_limit_rub:.2f}",
            daily_used_rub=f"{bank_account.daily_used_rub:.2f}",
            is_active=bank_account.is_active,
        )
        if bank_account is not None
        else None
    )
    return AdminTraderDetailResponse(
        id=trader.id,
        name=trader.name,
        api_key=trader.api_key or "",
        spread_rate=f"{trader.spread_rate:.6f}",
        is_online=trader.is_online,
        is_banned=trader.is_banned,
        consecutive_skips=trader.consecutive_skips,
        telegram_chat_id=trader.telegram_chat_id,
        available_usdt=f"{available_usdt:.6f}",
        frozen_usdt=f"{frozen_usdt:.6f}",
        insurance_usdt=f"{insurance_usdt:.6f}",
        bank_account=bank_resp,
        created_at=trader.created_at,
    )

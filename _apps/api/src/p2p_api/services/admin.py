"""Admin & Dispute Resolution Center service: maintenance mode, tariffs, P&L, and audit."""

from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from p2p_domain.enums import UserRole
from p2p_domain.exceptions import InvalidPayloadError, ResourceNotFoundError
from p2p_domain.finance import ZERO_USDT, quantize_rub, quantize_usdt
from p2p_domain.security import (
    create_jwt_token,
    generate_api_key,
    generate_api_secret,
    hash_password,
)
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import Settings
from p2p_api.db.models import (
    Account,
    AccountType,
    AuditLog,
    Dispute,
    DisputeMessage,
    Merchant,
    Order,
    OrderStatus,
    OwnerType,
    Receipt,
    ReceiptVerificationStatus,
    Trader,
    TraderBankAccount,
    User,
    WebhookDelivery,
    Withdrawal,
    WithdrawalStatus,
)
from p2p_api.db.redis import MAINTENANCE_MODE_KEY, is_maintenance_mode
from p2p_api.services.audit import record_audit_log
from p2p_api.services.ledger import get_or_create_account
from p2p_api.services.storage import S3ReceiptStorage
from p2p_api.services.trader import get_trader_balances

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class AdminStartupCredentials:
    username: str
    password: str
    token: str
    user_id: UUID


async def generate_startup_admin_credentials(
    session: AsyncSession,
    settings: Settings,
    *,
    admin_username: str = "admin",
) -> AdminStartupCredentials:
    """Ensure an admin user exists on startup and generate high-entropy credentials."""
    stmt = (
        select(User)
        .where(
            (User.telegram_username == admin_username)
            | (User.role == UserRole.ADMIN.value)
        )
        .limit(1)
    )
    admin_user = (await session.execute(stmt)).scalar_one_or_none()

    raw_password = secrets.token_urlsafe(16)
    hashed_pwd = hash_password(raw_password)

    if admin_user is None:
        admin_user = User(
            telegram_username=admin_username,
            role=UserRole.ADMIN.value,
            password_hash=hashed_pwd,
            is_banned=False,
        )
        session.add(admin_user)
    else:
        admin_user.telegram_username = admin_username
        admin_user.role = UserRole.ADMIN.value
        admin_user.password_hash = hashed_pwd
        admin_user.is_banned = False

    await session.commit()
    await session.refresh(admin_user)

    admin_token = create_jwt_token(
        {"sub": str(admin_user.id), "role": UserRole.ADMIN.value, "type": "access"},
        settings.jwt_secret_key,
        expires_in_seconds=settings.jwt_access_token_expires_seconds,
    )

    logger.info(
        "Admin credentials generated on application startup: username=%s password=%s",
        admin_username,
        raw_password,
    )

    return AdminStartupCredentials(
        username=admin_username,
        password=raw_password,
        token=admin_token,
        user_id=admin_user.id,
    )


@dataclass(frozen=True, slots=True)
class DisputeDetails:
    dispute: Dispute
    order: Order
    receipts: list[Receipt]
    receipt_urls: dict[UUID, str]
    messages: list[DisputeMessage]
    audit_logs: list[AuditLog]
    webhook_deliveries: list[WebhookDelivery]


@dataclass(frozen=True, slots=True)
class PlatformPnlReport:
    paid_orders_count: int
    total_volume_rub: Decimal
    total_volume_usdt: Decimal
    total_platform_fees_usdt: Decimal
    total_trader_spreads_usdt: Decimal
    total_withdrawal_fees_usdt: Decimal
    platform_fee_account_balance_usdt: Decimal


async def set_maintenance_mode(
    session: AsyncSession,
    *,
    redis_client: Redis,
    enabled: bool,
) -> bool:
    """Enable or disable global system:maintenance_mode flag in Redis."""
    await redis_client.set(MAINTENANCE_MODE_KEY, "1" if enabled else "0")
    await record_audit_log(
        session,
        actor_type="admin",
        actor_id="admin",
        action="system.maintenance_mode_changed",
        payload={"enabled": enabled},
    )
    await session.commit()
    return await is_maintenance_mode(redis_client)


async def update_merchant_fee_rate(
    session: AsyncSession,
    *,
    merchant_id: UUID,
    fee_rate: Decimal,
) -> Merchant:
    """Update individual merchant commission rate ([MVP])."""
    normalized = quantize_usdt(fee_rate)
    if normalized < ZERO_USDT or normalized >= Decimal("1.000000"):
        raise InvalidPayloadError("fee_rate must be between 0 and 1")

    merchant = (
        await session.execute(
            select(Merchant).where(Merchant.id == merchant_id).with_for_update()
        )
    ).scalar_one_or_none()
    if merchant is None:
        raise ResourceNotFoundError("Merchant not found")

    old_rate = merchant.fee_rate
    merchant.fee_rate = normalized
    await record_audit_log(
        session,
        actor_type="admin",
        actor_id="admin",
        action="merchant.fee_rate_updated",
        merchant_id=merchant.id,
        payload={"old_fee_rate": str(old_rate), "new_fee_rate": str(normalized)},
    )
    await session.commit()
    await session.refresh(merchant)
    return merchant


async def list_disputes(
    session: AsyncSession,
    *,
    unresolved_only: bool = True,
    limit: int = 50,
) -> list[Dispute]:
    """List disputes for the Dispute Resolution Center."""
    stmt = select(Dispute)
    if unresolved_only:
        stmt = stmt.where(Dispute.verdict.is_(None))
    stmt = stmt.order_by(Dispute.created_at.desc()).limit(limit)
    return list((await session.execute(stmt)).scalars().all())


async def get_dispute_details(
    session: AsyncSession,
    *,
    settings: Settings,
    order_id: UUID,
) -> DisputeDetails:
    """Fetch full split-screen dispute view: order, QR, PDF receipts, chat, and timeline."""
    order = (
        await session.execute(select(Order).where(Order.id == order_id))
    ).scalar_one_or_none()
    dispute = None
    if order is None:
        dispute = (
            await session.execute(select(Dispute).where(Dispute.id == order_id))
        ).scalar_one_or_none()
        if dispute is not None:
            order = (
                await session.execute(select(Order).where(Order.id == dispute.order_id))
            ).scalar_one_or_none()
    else:
        dispute = (
            await session.execute(select(Dispute).where(Dispute.order_id == order.id))
        ).scalar_one_or_none()

    if order is None or dispute is None:
        raise ResourceNotFoundError("Dispute not found")

    receipts = list(
        (
            await session.execute(
                select(Receipt)
                .where(Receipt.order_id == order.id)
                .order_by(Receipt.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    storage = S3ReceiptStorage(settings)
    receipt_urls: dict[UUID, str] = {}
    for receipt in receipts:
        receipt_urls[receipt.id] = await storage.get_presigned_receipt_url(
            receipt.storage_key
        )

    messages = list(
        (
            await session.execute(
                select(DisputeMessage)
                .where(DisputeMessage.dispute_id == dispute.id)
                .order_by(DisputeMessage.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    audit_logs = list(
        (
            await session.execute(
                select(AuditLog)
                .where(AuditLog.order_id == order.id)
                .order_by(AuditLog.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    webhook_deliveries = list(
        (
            await session.execute(
                select(WebhookDelivery)
                .where(WebhookDelivery.order_id == order.id)
                .order_by(WebhookDelivery.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    return DisputeDetails(
        dispute=dispute,
        order=order,
        receipts=receipts,
        receipt_urls=receipt_urls,
        messages=messages,
        audit_logs=audit_logs,
        webhook_deliveries=webhook_deliveries,
    )


async def get_platform_pnl_report(session: AsyncSession) -> PlatformPnlReport:
    """Calculate platform P&L summary from settled orders, completed withdrawals, and fee account."""
    paid_orders = list(
        (
            await session.execute(
                select(Order).where(Order.status == OrderStatus.PAID.value)
            )
        )
        .scalars()
        .all()
    )
    completed_withdrawals = list(
        (
            await session.execute(
                select(Withdrawal).where(
                    Withdrawal.status == WithdrawalStatus.COMPLETED.value
                )
            )
        )
        .scalars()
        .all()
    )
    fee_account = (
        await session.execute(
            select(Account).where(
                Account.account_type == AccountType.PLATFORM_FEE.value,
                Account.owner_key == OwnerType.PLATFORM.value,
            )
        )
    ).scalar_one_or_none()

    total_rub = quantize_rub(
        sum((o.amount_rub for o in paid_orders), start=Decimal("0.00"))
    )
    total_usdt = quantize_usdt(
        sum((o.amount_usdt for o in paid_orders), start=ZERO_USDT)
    )
    total_fees = quantize_usdt(
        sum((o.platform_fee_usdt for o in paid_orders), start=ZERO_USDT)
    )
    total_spreads = quantize_usdt(
        sum((o.trader_spread_usdt for o in paid_orders), start=ZERO_USDT)
    )
    total_withdrawal_fees = quantize_usdt(
        sum((w.network_fee_usdt for w in completed_withdrawals), start=ZERO_USDT)
    )
    fee_balance = fee_account.balance_usdt if fee_account is not None else ZERO_USDT

    return PlatformPnlReport(
        paid_orders_count=len(paid_orders),
        total_volume_rub=total_rub,
        total_volume_usdt=total_usdt,
        total_platform_fees_usdt=total_fees,
        total_trader_spreads_usdt=total_spreads,
        total_withdrawal_fees_usdt=total_withdrawal_fees,
        platform_fee_account_balance_usdt=fee_balance,
    )


async def list_audit_logs(
    session: AsyncSession,
    *,
    order_id: UUID | None = None,
    trace_id: str | None = None,
    merchant_id: UUID | None = None,
    trader_id: UUID | None = None,
    action: str | None = None,
    limit: int = 100,
) -> list[AuditLog]:
    """Query append-only audit logs with optional contextual filters."""
    stmt = select(AuditLog)
    if order_id is not None:
        stmt = stmt.where(AuditLog.order_id == order_id)
    if trace_id is not None:
        stmt = stmt.where(AuditLog.trace_id == trace_id)
    if merchant_id is not None:
        stmt = stmt.where(AuditLog.merchant_id == merchant_id)
    if trader_id is not None:
        stmt = stmt.where(AuditLog.trader_id == trader_id)
    if action is not None:
        stmt = stmt.where(AuditLog.action == action)
    stmt = stmt.order_by(AuditLog.created_at.desc()).limit(limit)
    return list((await session.execute(stmt)).scalars().all())


async def list_admin_orders(
    session: AsyncSession,
    *,
    status_filter: str | None = None,
    merchant_id: UUID | None = None,
    trader_id: UUID | None = None,
    limit: int = 50,
) -> list[Order]:
    """Query orders across the platform with optional filters for admin management."""
    stmt = select(Order)
    if status_filter:
        stmt = stmt.where(Order.status == status_filter.strip().lower())
    if merchant_id is not None:
        stmt = stmt.where(Order.merchant_id == merchant_id)
    if trader_id is not None:
        stmt = stmt.where(Order.trader_id == trader_id)
    stmt = stmt.order_by(Order.created_at.desc()).limit(limit)
    return list((await session.execute(stmt)).scalars().all())


async def get_admin_order(
    session: AsyncSession,
    *,
    settings: Settings,
    order_id: UUID,
) -> tuple[Order, str | None]:
    """Fetch order details and generate receipt presigned URL if verified receipt exists."""
    stmt = select(Order).where(Order.id == order_id)
    order = (await session.execute(stmt)).scalar_one_or_none()
    if order is None:
        raise ResourceNotFoundError("Order not found")

    receipt_url: str | None = None
    receipt = (
        await session.execute(
            select(Receipt)
            .where(
                Receipt.order_id == order.id,
                Receipt.verification_status == ReceiptVerificationStatus.VERIFIED.value,
            )
            .order_by(Receipt.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if receipt is not None:
        storage = S3ReceiptStorage(settings)
        receipt_url = await storage.get_presigned_receipt_url(receipt.storage_key)

    return order, receipt_url


async def create_merchant(
    session: AsyncSession,
    *,
    name: str,
    fee_rate: Decimal,
    is_active: bool = True,
) -> tuple[Merchant, str]:
    """Create a new merchant with generated API credentials and record audit log."""
    api_key = generate_api_key(prefix="pk")
    api_secret = generate_api_secret()
    merchant = Merchant(
        name=name.strip(),
        api_key=api_key,
        api_secret=api_secret,
        fee_rate=fee_rate,
        is_active=is_active,
    )
    session.add(merchant)
    await session.flush()
    await record_audit_log(
        session,
        actor_type=OwnerType.PLATFORM.value,
        actor_id=None,
        action="admin.merchant_created",
        merchant_id=merchant.id,
        payload={
            "merchant_id": str(merchant.id),
            "name": merchant.name,
            "fee_rate": str(merchant.fee_rate),
        },
    )
    await session.commit()
    await session.refresh(merchant)
    return merchant, api_secret


async def list_merchants(
    session: AsyncSession,
    *,
    is_active: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Merchant]:
    """List platform merchants with optional active filter and pagination."""
    stmt = select(Merchant)
    if is_active is not None:
        stmt = stmt.where(Merchant.is_active == is_active)
    stmt = stmt.order_by(Merchant.created_at.desc()).offset(offset).limit(limit)
    return list((await session.execute(stmt)).scalars().all())


async def get_admin_merchant(
    session: AsyncSession,
    *,
    merchant_id: UUID,
) -> tuple[Merchant, Decimal, Decimal]:
    """Fetch merchant details along with Available and Frozen USDT balances."""
    merchant = (
        await session.execute(select(Merchant).where(Merchant.id == merchant_id))
    ).scalar_one_or_none()
    if merchant is None:
        raise ResourceNotFoundError("Merchant not found")
    avail = await get_or_create_account(
        session,
        account_type=AccountType.MERCHANT_AVAILABLE,
        owner_type=OwnerType.MERCHANT,
        owner_id=merchant.id,
    )
    frozen = await get_or_create_account(
        session,
        account_type=AccountType.MERCHANT_FROZEN,
        owner_type=OwnerType.MERCHANT,
        owner_id=merchant.id,
    )
    return merchant, avail.balance_usdt, frozen.balance_usdt


async def update_merchant_status(
    session: AsyncSession,
    *,
    merchant_id: UUID,
    fee_rate: Decimal | None = None,
    is_active: bool | None = None,
) -> Merchant:
    """Update merchant fee rate and/or active status."""
    merchant = (
        await session.execute(
            select(Merchant).where(Merchant.id == merchant_id).with_for_update()
        )
    ).scalar_one_or_none()
    if merchant is None:
        raise ResourceNotFoundError("Merchant not found")
    payload: dict[str, str | bool] = {}
    if fee_rate is not None:
        merchant.fee_rate = fee_rate
        payload["fee_rate"] = str(fee_rate)
    if is_active is not None:
        merchant.is_active = is_active
        payload["is_active"] = is_active
    await record_audit_log(
        session,
        actor_type=OwnerType.PLATFORM.value,
        actor_id=None,
        action="admin.merchant_updated",
        merchant_id=merchant.id,
        payload=payload,
    )
    await session.commit()
    await session.refresh(merchant)
    return merchant


async def create_trader(
    session: AsyncSession,
    *,
    name: str,
    spread_rate: Decimal = Decimal("0.015000"),
    telegram_chat_id: str | None = None,
) -> Trader:
    """Create a new trader with generated API key and record audit log."""
    api_key = generate_api_key(prefix="tk")
    trader = Trader(
        name=name.strip(),
        api_key=api_key,
        spread_rate=spread_rate,
        telegram_chat_id=telegram_chat_id,
        is_online=False,
    )
    session.add(trader)
    await session.flush()
    await record_audit_log(
        session,
        actor_type=OwnerType.PLATFORM.value,
        actor_id=None,
        action="admin.trader_created",
        trader_id=trader.id,
        payload={
            "trader_id": str(trader.id),
            "name": trader.name,
            "spread_rate": str(trader.spread_rate),
        },
    )
    await session.commit()
    await session.refresh(trader)
    return trader


async def list_traders(
    session: AsyncSession,
    *,
    is_online: bool | None = None,
    is_banned: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Trader]:
    """List platform traders with optional filters and pagination."""
    stmt = select(Trader)
    if is_online is not None:
        stmt = stmt.where(Trader.is_online == is_online)
    if is_banned is not None:
        stmt = stmt.where(Trader.is_banned == is_banned)
    stmt = stmt.order_by(Trader.created_at.desc()).offset(offset).limit(limit)
    return list((await session.execute(stmt)).scalars().all())


async def get_admin_trader(
    session: AsyncSession,
    *,
    trader_id: UUID,
) -> tuple[Trader, Decimal, Decimal, Decimal, TraderBankAccount | None]:
    """Fetch trader details with segmented USDT balances and active bank profile."""
    trader = (
        await session.execute(select(Trader).where(Trader.id == trader_id))
    ).scalar_one_or_none()
    if trader is None:
        raise ResourceNotFoundError("Trader not found")
    balances = await get_trader_balances(session, trader_id=trader.id)
    bank_account = (
        await session.execute(
            select(TraderBankAccount)
            .where(
                TraderBankAccount.trader_id == trader.id,
                TraderBankAccount.is_active.is_(True),
            )
            .order_by(TraderBankAccount.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return (
        trader,
        balances.available_usdt,
        balances.frozen_usdt,
        balances.insurance_usdt,
        bank_account,
    )


async def update_trader_ban_status(
    session: AsyncSession,
    *,
    trader_id: UUID,
    is_banned: bool,
) -> Trader:
    """Update trader ban status and record platform audit log."""
    trader = (
        await session.execute(
            select(Trader).where(Trader.id == trader_id).with_for_update()
        )
    ).scalar_one_or_none()
    if trader is None:
        raise ResourceNotFoundError("Trader not found")
    trader.is_banned = is_banned
    if is_banned:
        trader.is_online = False
    action = "admin.trader_banned" if is_banned else "admin.trader_unbanned"
    await record_audit_log(
        session,
        actor_type=OwnerType.PLATFORM.value,
        actor_id=None,
        action=action,
        trader_id=trader.id,
        payload={"trader_id": str(trader.id), "is_banned": is_banned},
    )
    await session.commit()
    await session.refresh(trader)
    return trader


SYSTEM_SETTINGS_KEY = "system:platform_settings"


async def get_platform_settings(
    settings: Settings,
    redis_client: Redis | None = None,
) -> dict[str, Any]:
    """Retrieve current platform settings from Redis cache or config defaults."""
    cached: dict[str, Any] = {}
    if redis_client is not None:
        try:
            raw = await redis_client.get(SYSTEM_SETTINGS_KEY)
            if raw:
                import json

                cached = json.loads(raw)
        except Exception:
            pass

    spread_platform = Decimal(
        str(cached.get("spread_platform", settings.default_platform_spread))
    )
    service_fee_rate = Decimal(str(cached.get("service_fee_rate", "0.015000")))
    trader_reward_rate = Decimal(str(cached.get("trader_reward_rate", "0.010000")))
    min_order_rub = Decimal(
        str(cached.get("min_order_rub", settings.starter_min_order_rub))
    )
    max_order_rub = Decimal(
        str(cached.get("max_order_rub", settings.starter_max_order_rub))
    )
    min_withdrawal_usdt = Decimal(
        str(cached.get("min_withdrawal_usdt", settings.min_withdrawal_usdt))
    )
    network_fee_usdt = Decimal(
        str(cached.get("network_fee_usdt", settings.default_network_fee_usdt))
    )
    trader_min_available_usdt = Decimal(
        str(cached.get("trader_min_available_usdt", settings.trader_min_available_usdt))
    )
    updated_at_str = cached.get("updated_at")
    updated_at = (
        datetime.fromisoformat(updated_at_str) if updated_at_str else datetime.now(UTC)
    )

    return {
        "spread_platform": f"{spread_platform:.6f}",
        "service_fee_rate": f"{service_fee_rate:.6f}",
        "trader_reward_rate": f"{trader_reward_rate:.6f}",
        "min_order_rub": f"{min_order_rub:.2f}",
        "max_order_rub": f"{max_order_rub:.2f}",
        "min_withdrawal_usdt": f"{min_withdrawal_usdt:.6f}",
        "network_fee_usdt": f"{network_fee_usdt:.6f}",
        "trader_min_available_usdt": f"{trader_min_available_usdt:.6f}",
        "updated_at": updated_at,
    }


async def update_platform_settings(
    session: AsyncSession,
    *,
    settings: Settings,
    redis_client: Redis,
    payload: Any,
    actor_id: str | None = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    """Validate, cache, and audit update to global platform parameters."""
    current = await get_platform_settings(settings, redis_client)

    new_spread = (
        payload.spread_platform
        if payload.spread_platform is not None
        else Decimal(current["spread_platform"])
    )
    new_fee_rate = (
        payload.service_fee_rate
        if payload.service_fee_rate is not None
        else Decimal(current["service_fee_rate"])
    )
    new_reward_rate = (
        payload.trader_reward_rate
        if payload.trader_reward_rate is not None
        else Decimal(current["trader_reward_rate"])
    )
    new_min_rub = (
        payload.min_order_rub
        if payload.min_order_rub is not None
        else Decimal(current["min_order_rub"])
    )
    new_max_rub = (
        payload.max_order_rub
        if payload.max_order_rub is not None
        else Decimal(current["max_order_rub"])
    )

    if new_reward_rate > new_fee_rate:
        raise InvalidPayloadError("trader_reward_rate cannot exceed service_fee_rate")
    if new_min_rub > new_max_rub:
        raise InvalidPayloadError("min_order_rub cannot exceed max_order_rub")

    now = datetime.now(UTC)
    saved_data = {
        "spread_platform": str(new_spread),
        "service_fee_rate": str(new_fee_rate),
        "trader_reward_rate": str(new_reward_rate),
        "min_order_rub": str(new_min_rub),
        "max_order_rub": str(new_max_rub),
        "min_withdrawal_usdt": current["min_withdrawal_usdt"],
        "network_fee_usdt": current["network_fee_usdt"],
        "trader_min_available_usdt": current["trader_min_available_usdt"],
        "updated_at": now.isoformat(),
    }
    import json

    await redis_client.set(SYSTEM_SETTINGS_KEY, json.dumps(saved_data))

    audit_payload = {
        "spread_platform": str(new_spread),
        "service_fee_rate": str(new_fee_rate),
        "trader_reward_rate": str(new_reward_rate),
        "min_order_rub": str(new_min_rub),
        "max_order_rub": str(new_max_rub),
    }
    await record_audit_log(
        session,
        actor_type=OwnerType.PLATFORM.value,
        actor_id=actor_id,
        action="admin.update_settings",
        payload=audit_payload,
        trace_id=trace_id,
    )
    await session.commit()

    return {
        "spread_platform": f"{new_spread:.6f}",
        "service_fee_rate": f"{new_fee_rate:.6f}",
        "trader_reward_rate": f"{new_reward_rate:.6f}",
        "min_order_rub": f"{new_min_rub:.2f}",
        "max_order_rub": f"{new_max_rub:.2f}",
        "min_withdrawal_usdt": current["min_withdrawal_usdt"],
        "network_fee_usdt": current["network_fee_usdt"],
        "trader_min_available_usdt": current["trader_min_available_usdt"],
        "updated_at": now,
    }

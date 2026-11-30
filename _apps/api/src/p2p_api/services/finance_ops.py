"""Deposits, 2FA (TOTP), whitelist address lockouts, and USDT withdrawal lifecycle."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from p2p_domain.exceptions import (
    InvalidOrderStateError,
    MaintenanceModeError,
    ResourceNotFoundError,
    TwoFactorRequiredError,
    WhitelistLockedError,
    WithdrawalPolicyError,
)
from p2p_domain.finance import ZERO_USDT, quantize_usdt
from p2p_domain.security import generate_totp_secret, verify_totp
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import Settings
from p2p_api.db.models import (
    AccountType,
    Merchant,
    OwnerType,
    Trader,
    User,
    Withdrawal,
    WithdrawalStatus,
)
from p2p_api.db.redis import is_circuit_breaker_active
from p2p_api.services.audit import record_audit_log
from p2p_api.services.ledger import (
    complete_withdrawal_escrow,
    deposit_to_account,
    get_or_create_account,
    release_withdrawal_escrow,
    reserve_withdrawal_escrow,
)


def _as_utc(dt: datetime) -> datetime:
    """Normalize datetime to timezone-aware UTC."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


async def _load_owner_for_update(
    session: AsyncSession,
    *,
    owner_type: OwnerType,
    owner_id: UUID,
) -> Merchant | Trader | User:
    """Load user, merchant or trader record with row-level lock for transactional mutation."""
    if owner_type == OwnerType.USER:
        stmt = select(User).where(User.id == owner_id).with_for_update()
    elif owner_type == OwnerType.TRADER:
        stmt = select(Trader).where(Trader.id == owner_id).with_for_update()
    elif owner_type == OwnerType.MERCHANT:
        stmt = select(Merchant).where(Merchant.id == owner_id).with_for_update()
    else:
        raise ValueError(f"Unsupported owner_type: {owner_type.value}")

    owner = (await session.execute(stmt)).scalar_one_or_none()
    if owner is None:
        raise ResourceNotFoundError(f"{owner_type.value.title()} not found")
    return owner


async def deposit_owner_usdt(
    session: AsyncSession,
    *,
    owner_type: OwnerType,
    owner_id: UUID,
    amount_usdt: Decimal,
    account_type: AccountType,
    idempotency_key: str,
    actor_id: str | None = None,
) -> Decimal:
    """Credit USDT deposit to trader/merchant available or trader insurance account."""
    normalized = quantize_usdt(amount_usdt)
    if normalized <= ZERO_USDT:
        raise WithdrawalPolicyError("Deposit amount must be positive")
    allowed_accounts = (
        {AccountType.TRADER_AVAILABLE, AccountType.TRADER_INSURANCE}
        if owner_type == OwnerType.TRADER
        else (
            {AccountType.USER_AVAILABLE}
            if owner_type == OwnerType.USER
            else {AccountType.MERCHANT_AVAILABLE}
        )
    )
    if account_type not in allowed_accounts:
        raise WithdrawalPolicyError("Unsupported target deposit account type")

    await _load_owner_for_update(session, owner_type=owner_type, owner_id=owner_id)
    ref_id = uuid4()
    await deposit_to_account(
        session,
        owner_type=owner_type,
        owner_id=owner_id,
        account_type=account_type,
        amount_usdt=normalized,
        reference_id=ref_id,
        idempotency_key=idempotency_key,
    )
    account = await get_or_create_account(
        session,
        account_type=account_type,
        owner_type=owner_type,
        owner_id=owner_id,
    )
    await record_audit_log(
        session,
        actor_type="admin",
        actor_id=actor_id or "admin",
        action="finance.deposit",
        merchant_id=owner_id if owner_type == OwnerType.MERCHANT else None,
        trader_id=owner_id if owner_type == OwnerType.TRADER else None,
        payload={
            "account_type": account_type.value,
            "amount_usdt": str(normalized),
            "idempotency_key": idempotency_key,
        },
    )
    await session.commit()
    await session.refresh(account)
    return account.balance_usdt


async def setup_owner_totp(
    session: AsyncSession,
    *,
    owner_type: OwnerType,
    owner_id: UUID,
) -> tuple[str, str]:
    """Generate and persist a TOTP secret for a trader or merchant."""
    owner = await _load_owner_for_update(
        session, owner_type=owner_type, owner_id=owner_id
    )
    secret = generate_totp_secret()
    owner.totp_secret = secret
    await record_audit_log(
        session,
        actor_type=owner_type.value,
        actor_id=str(owner_id),
        action="security.2fa_configured",
        merchant_id=owner_id if owner_type == OwnerType.MERCHANT else None,
        trader_id=owner_id if owner_type == OwnerType.TRADER else None,
        payload={"configured": True},
    )
    await session.commit()
    label = f"P2P:{owner_type.value}:{owner_id}"
    uri = f"otpauth://totp/{label}?secret={secret}&issuer=P2PPlatform"
    return secret, uri


async def configure_whitelist_address(
    session: AsyncSession,
    *,
    settings: Settings,
    owner_type: OwnerType,
    owner_id: UUID,
    address: str,
    totp_code: str,
    now: datetime | None = None,
) -> datetime:
    """Set or rotate withdrawal whitelist address with mandatory 2FA and 24h unlock delay."""
    current_time = now or datetime.now(UTC)
    owner = await _load_owner_for_update(
        session, owner_type=owner_type, owner_id=owner_id
    )
    if not verify_totp(
        owner.totp_secret, totp_code, timestamp=current_time.timestamp()
    ):
        raise TwoFactorRequiredError()

    cleaned_address = address.strip()
    if len(cleaned_address) < 8:
        raise WithdrawalPolicyError("Invalid withdrawal address")

    unlock_at = current_time + timedelta(hours=settings.whitelist_unlock_delay_hours)
    owner.whitelist_address = cleaned_address
    owner.whitelist_unlock_at = unlock_at

    await record_audit_log(
        session,
        actor_type=owner_type.value,
        actor_id=str(owner_id),
        action="security.whitelist_updated",
        merchant_id=owner_id if owner_type == OwnerType.MERCHANT else None,
        trader_id=owner_id if owner_type == OwnerType.TRADER else None,
        payload={
            "whitelist_address": cleaned_address,
            "whitelist_unlock_at": unlock_at.isoformat(),
        },
    )
    await session.commit()
    return unlock_at


async def request_withdrawal(
    session: AsyncSession,
    *,
    settings: Settings,
    owner_type: OwnerType,
    owner_id: UUID,
    target_address: str,
    amount_usdt: Decimal,
    totp_code: str,
    now: datetime | None = None,
    redis_client: Redis | None = None,
) -> Withdrawal:
    """Create a withdrawal request enforcing min amount, network fee, 2FA, whitelist, and cooldown."""
    if redis_client is not None and await is_circuit_breaker_active(redis_client):
        raise MaintenanceModeError(
            "Platform withdrawals temporarily paused by financial circuit breaker"
        )

    current_time = now or datetime.now(UTC)
    normalized_amount = quantize_usdt(amount_usdt)
    network_fee = quantize_usdt(settings.default_network_fee_usdt)

    if normalized_amount < settings.min_withdrawal_usdt:
        raise WithdrawalPolicyError(
            f"Minimum withdrawal amount is {settings.min_withdrawal_usdt} USDT"
        )
    if normalized_amount <= network_fee:
        raise WithdrawalPolicyError(
            "Withdrawal amount must strictly exceed network fee"
        )

    owner = await _load_owner_for_update(
        session, owner_type=owner_type, owner_id=owner_id
    )
    if not verify_totp(
        owner.totp_secret, totp_code, timestamp=current_time.timestamp()
    ):
        raise TwoFactorRequiredError()

    cleaned_target = target_address.strip()
    if (
        not owner.whitelist_address
        or owner.whitelist_address != cleaned_target
        or owner.whitelist_unlock_at is None
        or _as_utc(owner.whitelist_unlock_at) > current_time
    ):
        raise WhitelistLockedError()

    if owner_type == OwnerType.TRADER:
        cooldown_cutoff = current_time - timedelta(
            hours=settings.trader_withdrawal_cooldown_hours
        )
        recent = (
            await session.execute(
                select(Withdrawal.id)
                .where(
                    Withdrawal.owner_type == OwnerType.TRADER.value,
                    Withdrawal.owner_id == owner_id,
                    Withdrawal.status != WithdrawalStatus.CANCELED.value,
                    Withdrawal.created_at >= cooldown_cutoff,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if recent is not None:
            raise WithdrawalPolicyError(
                "Starter tier traders may request at most 1 withdrawal per 24 hours"
            )

    withdrawal = Withdrawal(
        owner_type=owner_type.value,
        owner_id=owner_id,
        target_address=cleaned_target,
        amount_usdt=normalized_amount,
        network_fee_usdt=network_fee,
        status=WithdrawalStatus.PENDING.value,
        created_at=current_time,
    )
    session.add(withdrawal)
    await session.flush()

    await reserve_withdrawal_escrow(
        session,
        owner_type=owner_type,
        owner_id=owner_id,
        withdrawal_id=withdrawal.id,
        amount_usdt=normalized_amount,
        idempotency_key=f"withdrawal:{withdrawal.id}:reserve",
    )

    await record_audit_log(
        session,
        actor_type=owner_type.value,
        actor_id=str(owner_id),
        action="withdrawal.requested",
        merchant_id=owner_id if owner_type == OwnerType.MERCHANT else None,
        trader_id=owner_id if owner_type == OwnerType.TRADER else None,
        payload={
            "withdrawal_id": str(withdrawal.id),
            "amount_usdt": str(normalized_amount),
            "network_fee_usdt": str(network_fee),
            "target_address": cleaned_target,
        },
    )
    await session.commit()
    await session.refresh(withdrawal)
    return withdrawal


async def confirm_withdrawal(
    session: AsyncSession,
    *,
    withdrawal_id: UUID,
    tx_hash: str,
    now: datetime | None = None,
) -> Withdrawal:
    """Mark a pending withdrawal completed after blockchain broadcast and settle ledger."""
    current_time = now or datetime.now(UTC)
    withdrawal = (
        await session.execute(
            select(Withdrawal).where(Withdrawal.id == withdrawal_id).with_for_update()
        )
    ).scalar_one_or_none()
    if withdrawal is None:
        raise ResourceNotFoundError("Withdrawal not found")
    if withdrawal.status != WithdrawalStatus.PENDING.value:
        raise InvalidOrderStateError(
            f"Cannot confirm withdrawal in status {withdrawal.status}"
        )

    owner_type = OwnerType(withdrawal.owner_type)
    await complete_withdrawal_escrow(
        session,
        owner_type=owner_type,
        owner_id=withdrawal.owner_id,
        withdrawal_id=withdrawal.id,
        amount_usdt=withdrawal.amount_usdt,
        network_fee_usdt=withdrawal.network_fee_usdt,
        idempotency_key=f"withdrawal:{withdrawal.id}:complete",
    )
    withdrawal.status = WithdrawalStatus.COMPLETED.value
    withdrawal.tx_hash = tx_hash.strip()
    withdrawal.completed_at = current_time

    await record_audit_log(
        session,
        actor_type="admin",
        actor_id="admin",
        action="withdrawal.completed",
        merchant_id=withdrawal.owner_id if owner_type == OwnerType.MERCHANT else None,
        trader_id=withdrawal.owner_id if owner_type == OwnerType.TRADER else None,
        payload={
            "withdrawal_id": str(withdrawal.id),
            "tx_hash": withdrawal.tx_hash,
        },
    )
    await session.commit()
    await session.refresh(withdrawal)
    return withdrawal


async def fail_withdrawal(
    session: AsyncSession,
    *,
    withdrawal_id: UUID,
    reason: str,
    canceled: bool = False,
) -> Withdrawal:
    """Fail or cancel a pending withdrawal and return frozen USDT to available."""
    withdrawal = (
        await session.execute(
            select(Withdrawal).where(Withdrawal.id == withdrawal_id).with_for_update()
        )
    ).scalar_one_or_none()
    if withdrawal is None:
        raise ResourceNotFoundError("Withdrawal not found")
    if withdrawal.status != WithdrawalStatus.PENDING.value:
        raise InvalidOrderStateError(
            f"Cannot fail withdrawal in status {withdrawal.status}"
        )

    owner_type = OwnerType(withdrawal.owner_type)
    await release_withdrawal_escrow(
        session,
        owner_type=owner_type,
        owner_id=withdrawal.owner_id,
        withdrawal_id=withdrawal.id,
        amount_usdt=withdrawal.amount_usdt,
        idempotency_key=f"withdrawal:{withdrawal.id}:release",
    )
    withdrawal.status = (
        WithdrawalStatus.CANCELED.value if canceled else WithdrawalStatus.FAILED.value
    )
    withdrawal.failure_reason = reason

    await record_audit_log(
        session,
        actor_type="admin",
        actor_id="admin",
        action=f"withdrawal.{withdrawal.status}",
        merchant_id=withdrawal.owner_id if owner_type == OwnerType.MERCHANT else None,
        trader_id=withdrawal.owner_id if owner_type == OwnerType.TRADER else None,
        payload={"withdrawal_id": str(withdrawal.id), "reason": reason},
    )
    await session.commit()
    await session.refresh(withdrawal)
    return withdrawal


async def list_owner_withdrawals(
    session: AsyncSession,
    *,
    owner_type: OwnerType,
    owner_id: UUID,
    limit: int = 50,
) -> list[Withdrawal]:
    """Return recent withdrawals for a merchant or trader."""
    stmt = (
        select(Withdrawal)
        .where(
            Withdrawal.owner_type == owner_type.value,
            Withdrawal.owner_id == owner_id,
        )
        .order_by(Withdrawal.created_at.desc())
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars().all())


async def list_withdrawals(
    session: AsyncSession,
    *,
    status_filter: str | None = None,
    owner_type: OwnerType | None = None,
    limit: int = 50,
) -> list[Withdrawal]:
    """Return recent withdrawals across all merchants and traders for admin management."""
    stmt = select(Withdrawal)
    if status_filter:
        stmt = stmt.where(Withdrawal.status == status_filter.strip().lower())
    if owner_type:
        stmt = stmt.where(Withdrawal.owner_type == owner_type.value)
    stmt = stmt.order_by(Withdrawal.created_at.desc()).limit(limit)
    return list((await session.execute(stmt)).scalars().all())

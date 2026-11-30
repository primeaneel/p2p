"""Double-Entry Ledger service enforcing zero-sum balanced transactions and row locks."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID, uuid4

from p2p_domain.exceptions import InsufficientBalanceError
from p2p_domain.finance import ZERO_USDT, quantize_usdt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.db.models import (
    Account,
    AccountType,
    LedgerDirection,
    LedgerEntry,
    LedgerReferenceType,
    OwnerType,
)


@dataclass(frozen=True, slots=True)
class LedgerLine:
    """Single debit or credit leg of a balanced double-entry transaction."""

    account_id: UUID
    direction: LedgerDirection
    amount_usdt: Decimal


def _owner_key(owner_type: OwnerType, owner_id: UUID | None) -> str:
    """Format owner key string from owner UUID or platform role."""
    if owner_id is not None:
        return str(owner_id)
    return owner_type.value


async def get_or_create_account(
    session: AsyncSession,
    *,
    account_type: AccountType,
    owner_type: OwnerType,
    owner_id: UUID | None = None,
) -> Account:
    """Fetch or create a segmented ledger account row."""
    key = _owner_key(owner_type, owner_id)
    stmt = select(Account).where(
        Account.account_type == account_type.value,
        Account.owner_key == key,
    )
    account = (await session.execute(stmt)).scalar_one_or_none()
    if account is not None:
        return account

    account = Account(
        account_type=account_type.value,
        owner_type=owner_type.value,
        owner_id=owner_id,
        owner_key=key,
        balance_usdt=ZERO_USDT,
    )
    session.add(account)
    await session.flush()
    return account


async def post_transaction(
    session: AsyncSession,
    *,
    lines: list[LedgerLine],
    reference_type: LedgerReferenceType,
    reference_id: UUID,
    idempotency_key: str,
) -> UUID | None:
    """Atomically post balanced DEBIT/CREDIT entries and update materialized account balances.

    Per docs/DATA_MODEL.md templates, user/platform accounts are credit-normal:
    - CREDIT increases balance_usdt
    - DEBIT decreases balance_usdt (enforcing non-negative balance for non-external accounts)
    """
    if len(lines) < 2:
        raise ValueError("Double-entry transaction requires at least two lines")

    total_debit = ZERO_USDT
    total_credit = ZERO_USDT
    normalized_lines: list[LedgerLine] = []

    for line in lines:
        amount = quantize_usdt(line.amount_usdt)
        if amount <= ZERO_USDT:
            raise ValueError("Ledger entry amount_usdt must be strictly positive")
        if line.direction == LedgerDirection.DEBIT:
            total_debit += amount
        else:
            total_credit += amount
        normalized_lines.append(
            LedgerLine(
                account_id=line.account_id,
                direction=line.direction,
                amount_usdt=amount,
            )
        )

    if total_debit != total_credit:
        raise ValueError(
            f"Unbalanced ledger transaction: debit={total_debit} != credit={total_credit}"
        )

    first_key = f"{idempotency_key}:0"
    existing = (
        await session.execute(
            select(LedgerEntry.transaction_id).where(
                LedgerEntry.idempotency_key == first_key
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    account_ids = sorted({line.account_id for line in normalized_lines})
    locked_accounts_result = await session.execute(
        select(Account)
        .where(Account.id.in_(account_ids))
        .order_by(Account.id)
        .with_for_update()
    )
    accounts_by_id = {acc.id: acc for acc in locked_accounts_result.scalars().all()}
    if len(accounts_by_id) != len(account_ids):
        raise ValueError("One or more ledger accounts do not exist")

    tx_id = uuid4()
    for idx, line in enumerate(normalized_lines):
        account = accounts_by_id[line.account_id]
        if line.direction == LedgerDirection.DEBIT:
            if (
                account.owner_type != OwnerType.EXTERNAL.value
                and account.balance_usdt < line.amount_usdt
            ):
                raise InsufficientBalanceError(
                    f"Insufficient balance in account {account.account_type}"
                )
            account.balance_usdt = quantize_usdt(
                account.balance_usdt - line.amount_usdt
            )
        else:
            account.balance_usdt = quantize_usdt(
                account.balance_usdt + line.amount_usdt
            )

        session.add(
            LedgerEntry(
                transaction_id=tx_id,
                account_id=account.id,
                direction=line.direction.value,
                amount_usdt=line.amount_usdt,
                reference_type=reference_type.value,
                reference_id=reference_id,
                idempotency_key=f"{idempotency_key}:{idx}",
            )
        )

    await session.flush()
    return tx_id


async def lock_trader_escrow(
    session: AsyncSession,
    *,
    trader_id: UUID,
    order_id: UUID,
    amount_usdt: Decimal,
    idempotency_key: str,
) -> UUID | None:
    """Move amount_usdt from trader_available to trader_frozen on order acceptance."""
    available = await get_or_create_account(
        session,
        account_type=AccountType.TRADER_AVAILABLE,
        owner_type=OwnerType.TRADER,
        owner_id=trader_id,
    )
    frozen = await get_or_create_account(
        session,
        account_type=AccountType.TRADER_FROZEN,
        owner_type=OwnerType.TRADER,
        owner_id=trader_id,
    )
    return await post_transaction(
        session,
        lines=[
            LedgerLine(available.id, LedgerDirection.DEBIT, amount_usdt),
            LedgerLine(frozen.id, LedgerDirection.CREDIT, amount_usdt),
        ],
        reference_type=LedgerReferenceType.ORDER,
        reference_id=order_id,
        idempotency_key=idempotency_key,
    )


async def release_trader_escrow(
    session: AsyncSession,
    *,
    trader_id: UUID,
    order_id: UUID,
    amount_usdt: Decimal,
    idempotency_key: str,
    reference_type: LedgerReferenceType = LedgerReferenceType.ORDER,
) -> UUID | None:
    """Return amount_usdt from trader_frozen back to trader_available."""
    frozen = await get_or_create_account(
        session,
        account_type=AccountType.TRADER_FROZEN,
        owner_type=OwnerType.TRADER,
        owner_id=trader_id,
    )
    available = await get_or_create_account(
        session,
        account_type=AccountType.TRADER_AVAILABLE,
        owner_type=OwnerType.TRADER,
        owner_id=trader_id,
    )
    return await post_transaction(
        session,
        lines=[
            LedgerLine(frozen.id, LedgerDirection.DEBIT, amount_usdt),
            LedgerLine(available.id, LedgerDirection.CREDIT, amount_usdt),
        ],
        reference_type=reference_type,
        reference_id=order_id,
        idempotency_key=idempotency_key,
    )


async def settle_paid_order(
    session: AsyncSession,
    *,
    order_id: UUID,
    trader_id: UUID,
    merchant_id: UUID,
    frozen_usdt: Decimal,
    merchant_payout_usdt: Decimal,
    platform_fee_usdt: Decimal,
    trader_spread_usdt: Decimal,
    extra_delta_usdt: Decimal = ZERO_USDT,
    idempotency_key: str,
) -> UUID | None:
    """Settle a paid order: debit trader_frozen (+ optional slippage delta), credit merchant & fee."""
    trader_frozen = await get_or_create_account(
        session,
        account_type=AccountType.TRADER_FROZEN,
        owner_type=OwnerType.TRADER,
        owner_id=trader_id,
    )
    trader_available = await get_or_create_account(
        session,
        account_type=AccountType.TRADER_AVAILABLE,
        owner_type=OwnerType.TRADER,
        owner_id=trader_id,
    )
    trader_insurance = await get_or_create_account(
        session,
        account_type=AccountType.TRADER_INSURANCE,
        owner_type=OwnerType.TRADER,
        owner_id=trader_id,
    )
    merchant_available = await get_or_create_account(
        session,
        account_type=AccountType.MERCHANT_AVAILABLE,
        owner_type=OwnerType.MERCHANT,
        owner_id=merchant_id,
    )
    platform_fee = await get_or_create_account(
        session,
        account_type=AccountType.PLATFORM_FEE,
        owner_type=OwnerType.PLATFORM,
        owner_id=None,
    )

    lines: list[LedgerLine] = [
        LedgerLine(trader_frozen.id, LedgerDirection.DEBIT, frozen_usdt),
    ]

    remaining_delta = quantize_usdt(extra_delta_usdt)
    if remaining_delta > ZERO_USDT:
        from_available = min(trader_available.balance_usdt, remaining_delta)
        if from_available > ZERO_USDT:
            lines.append(
                LedgerLine(trader_available.id, LedgerDirection.DEBIT, from_available)
            )
            remaining_delta = quantize_usdt(remaining_delta - from_available)
        if remaining_delta > ZERO_USDT:
            lines.append(
                LedgerLine(trader_insurance.id, LedgerDirection.DEBIT, remaining_delta)
            )

    if merchant_payout_usdt > ZERO_USDT:
        lines.append(
            LedgerLine(
                merchant_available.id, LedgerDirection.CREDIT, merchant_payout_usdt
            )
        )
    if platform_fee_usdt > ZERO_USDT:
        lines.append(
            LedgerLine(platform_fee.id, LedgerDirection.CREDIT, platform_fee_usdt)
        )

    tx_id = await post_transaction(
        session,
        lines=lines,
        reference_type=LedgerReferenceType.ORDER,
        reference_id=order_id,
        idempotency_key=f"{idempotency_key}:settlement",
    )

    if trader_spread_usdt > ZERO_USDT:
        await post_transaction(
            session,
            lines=[
                LedgerLine(platform_fee.id, LedgerDirection.DEBIT, trader_spread_usdt),
                LedgerLine(
                    trader_available.id, LedgerDirection.CREDIT, trader_spread_usdt
                ),
            ],
            reference_type=LedgerReferenceType.ORDER,
            reference_id=order_id,
            idempotency_key=f"{idempotency_key}:spread",
        )

    return tx_id


async def settle_paid_user_order(
    session: AsyncSession,
    *,
    order_id: UUID,
    user_id: UUID,
    trader_id: UUID,
    amount_usdt: Decimal,
    service_fee_usdt: Decimal,
    trader_reward_usdt: Decimal,
    trader_collateral_usdt: Decimal,
    idempotency_key: str,
) -> UUID | None:
    """Settle a paid C2B user order: debit user_frozen & trader_frozen, credit trader_available & platform_fee."""
    user_frozen = await get_or_create_account(
        session,
        account_type=AccountType.USER_FROZEN,
        owner_type=OwnerType.USER,
        owner_id=user_id,
    )
    trader_frozen = await get_or_create_account(
        session,
        account_type=AccountType.TRADER_FROZEN,
        owner_type=OwnerType.TRADER,
        owner_id=trader_id,
    )
    trader_available = await get_or_create_account(
        session,
        account_type=AccountType.TRADER_AVAILABLE,
        owner_type=OwnerType.TRADER,
        owner_id=trader_id,
    )
    platform_fee = await get_or_create_account(
        session,
        account_type=AccountType.PLATFORM_FEE,
        owner_type=OwnerType.PLATFORM,
        owner_id=None,
    )

    total_user_usdt = quantize_usdt(amount_usdt + service_fee_usdt)
    collateral = quantize_usdt(trader_collateral_usdt)
    trader_payout = quantize_usdt(amount_usdt + trader_reward_usdt + collateral)
    platform_net_fee = quantize_usdt(service_fee_usdt - trader_reward_usdt)

    lines: list[LedgerLine] = [
        LedgerLine(user_frozen.id, LedgerDirection.DEBIT, total_user_usdt),
        LedgerLine(trader_frozen.id, LedgerDirection.DEBIT, collateral),
        LedgerLine(trader_available.id, LedgerDirection.CREDIT, trader_payout),
    ]
    if platform_net_fee > ZERO_USDT:
        lines.append(
            LedgerLine(platform_fee.id, LedgerDirection.CREDIT, platform_net_fee)
        )

    return await post_transaction(
        session,
        lines=lines,
        reference_type=LedgerReferenceType.ORDER,
        reference_id=order_id,
        idempotency_key=f"{idempotency_key}:user_settlement",
    )


async def re_reserve_from_available_or_insurance(
    session: AsyncSession,
    *,
    trader_id: UUID,
    order_id: UUID,
    amount_usdt: Decimal,
    idempotency_key: str,
) -> UUID | None:
    """Re-reserve USDT for an expired order appealed via dispute (Available then Insurance)."""
    trader_available = await get_or_create_account(
        session,
        account_type=AccountType.TRADER_AVAILABLE,
        owner_type=OwnerType.TRADER,
        owner_id=trader_id,
    )
    trader_insurance = await get_or_create_account(
        session,
        account_type=AccountType.TRADER_INSURANCE,
        owner_type=OwnerType.TRADER,
        owner_id=trader_id,
    )
    trader_frozen = await get_or_create_account(
        session,
        account_type=AccountType.TRADER_FROZEN,
        owner_type=OwnerType.TRADER,
        owner_id=trader_id,
    )

    needed = quantize_usdt(amount_usdt)
    from_available = min(trader_available.balance_usdt, needed)
    from_insurance = quantize_usdt(needed - from_available)

    lines: list[LedgerLine] = []
    if from_available > ZERO_USDT:
        lines.append(
            LedgerLine(trader_available.id, LedgerDirection.DEBIT, from_available)
        )
    if from_insurance > ZERO_USDT:
        lines.append(
            LedgerLine(trader_insurance.id, LedgerDirection.DEBIT, from_insurance)
        )
    lines.append(LedgerLine(trader_frozen.id, LedgerDirection.CREDIT, needed))

    return await post_transaction(
        session,
        lines=lines,
        reference_type=LedgerReferenceType.DISPUTE,
        reference_id=order_id,
        idempotency_key=idempotency_key,
    )


def _owner_account_types(owner_type: OwnerType) -> tuple[AccountType, AccountType]:
    """Map owner type to corresponding available and frozen ledger account types."""
    if owner_type == OwnerType.USER:
        return AccountType.USER_AVAILABLE, AccountType.USER_FROZEN
    if owner_type == OwnerType.TRADER:
        return AccountType.TRADER_AVAILABLE, AccountType.TRADER_FROZEN
    if owner_type == OwnerType.MERCHANT:
        return AccountType.MERCHANT_AVAILABLE, AccountType.MERCHANT_FROZEN
    raise ValueError(f"Unsupported balance owner_type: {owner_type.value}")


async def deposit_to_account(
    session: AsyncSession,
    *,
    owner_type: OwnerType,
    owner_id: UUID,
    account_type: AccountType,
    amount_usdt: Decimal,
    reference_id: UUID,
    idempotency_key: str,
) -> UUID | None:
    """Credit an owner's available or insurance account from external_settlement."""
    external = await get_or_create_account(
        session,
        account_type=AccountType.EXTERNAL_SETTLEMENT,
        owner_type=OwnerType.EXTERNAL,
        owner_id=None,
    )
    target = await get_or_create_account(
        session,
        account_type=account_type,
        owner_type=owner_type,
        owner_id=owner_id,
    )
    return await post_transaction(
        session,
        lines=[
            LedgerLine(external.id, LedgerDirection.DEBIT, amount_usdt),
            LedgerLine(target.id, LedgerDirection.CREDIT, amount_usdt),
        ],
        reference_type=LedgerReferenceType.DEPOSIT,
        reference_id=reference_id,
        idempotency_key=idempotency_key,
    )


async def reserve_withdrawal_escrow(
    session: AsyncSession,
    *,
    owner_type: OwnerType,
    owner_id: UUID,
    withdrawal_id: UUID,
    amount_usdt: Decimal,
    idempotency_key: str,
) -> UUID | None:
    """Move withdrawal amount_usdt from <owner>_available to <owner>_frozen."""
    avail_type, frozen_type = _owner_account_types(owner_type)
    available = await get_or_create_account(
        session, account_type=avail_type, owner_type=owner_type, owner_id=owner_id
    )
    frozen = await get_or_create_account(
        session, account_type=frozen_type, owner_type=owner_type, owner_id=owner_id
    )
    return await post_transaction(
        session,
        lines=[
            LedgerLine(available.id, LedgerDirection.DEBIT, amount_usdt),
            LedgerLine(frozen.id, LedgerDirection.CREDIT, amount_usdt),
        ],
        reference_type=LedgerReferenceType.WITHDRAWAL,
        reference_id=withdrawal_id,
        idempotency_key=idempotency_key,
    )


async def complete_withdrawal_escrow(
    session: AsyncSession,
    *,
    owner_type: OwnerType,
    owner_id: UUID,
    withdrawal_id: UUID,
    amount_usdt: Decimal,
    network_fee_usdt: Decimal,
    idempotency_key: str,
) -> UUID | None:
    """Settle confirmed withdrawal: debit <owner>_frozen, credit external & platform_fee."""
    _, frozen_type = _owner_account_types(owner_type)
    frozen = await get_or_create_account(
        session, account_type=frozen_type, owner_type=owner_type, owner_id=owner_id
    )
    external = await get_or_create_account(
        session,
        account_type=AccountType.EXTERNAL_SETTLEMENT,
        owner_type=OwnerType.EXTERNAL,
        owner_id=None,
    )
    platform_fee = await get_or_create_account(
        session,
        account_type=AccountType.PLATFORM_FEE,
        owner_type=OwnerType.PLATFORM,
        owner_id=None,
    )
    net_amount = quantize_usdt(amount_usdt - network_fee_usdt)
    if net_amount <= ZERO_USDT:
        raise ValueError("Withdrawal amount must exceed network_fee_usdt")

    lines = [
        LedgerLine(frozen.id, LedgerDirection.DEBIT, amount_usdt),
        LedgerLine(external.id, LedgerDirection.CREDIT, net_amount),
    ]
    if network_fee_usdt > ZERO_USDT:
        lines.append(
            LedgerLine(platform_fee.id, LedgerDirection.CREDIT, network_fee_usdt)
        )
    return await post_transaction(
        session,
        lines=lines,
        reference_type=LedgerReferenceType.WITHDRAWAL,
        reference_id=withdrawal_id,
        idempotency_key=idempotency_key,
    )


async def release_withdrawal_escrow(
    session: AsyncSession,
    *,
    owner_type: OwnerType,
    owner_id: UUID,
    withdrawal_id: UUID,
    amount_usdt: Decimal,
    idempotency_key: str,
) -> UUID | None:
    """Return reserved withdrawal funds from <owner>_frozen back to <owner>_available."""
    avail_type, frozen_type = _owner_account_types(owner_type)
    frozen = await get_or_create_account(
        session, account_type=frozen_type, owner_type=owner_type, owner_id=owner_id
    )
    available = await get_or_create_account(
        session, account_type=avail_type, owner_type=owner_type, owner_id=owner_id
    )
    return await post_transaction(
        session,
        lines=[
            LedgerLine(frozen.id, LedgerDirection.DEBIT, amount_usdt),
            LedgerLine(available.id, LedgerDirection.CREDIT, amount_usdt),
        ],
        reference_type=LedgerReferenceType.WITHDRAWAL,
        reference_id=withdrawal_id,
        idempotency_key=idempotency_key,
    )

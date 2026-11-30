"""Strict Decimal financial calculations and rounding rules (docs/DATA_MODEL.md)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

USDT_QUANT = Decimal("0.000001")
RUB_QUANT = Decimal("0.01")
ZERO_USDT = Decimal("0.000000")


def quantize_usdt(value: Decimal) -> Decimal:
    """Quantize a Decimal amount or rate to 6 decimal places using ROUND_HALF_UP."""
    return value.quantize(USDT_QUANT, rounding=ROUND_HALF_UP)


def quantize_rub(value: Decimal) -> Decimal:
    """Quantize a RUB fiat amount to 2 decimal places using ROUND_HALF_UP."""
    return value.quantize(RUB_QUANT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True, slots=True)
class OrderFinancials:
    """Immutable financial snapshot locked when an order is created."""

    amount_rub: Decimal
    rate_locked: Decimal
    amount_usdt: Decimal
    platform_fee_usdt: Decimal
    merchant_payout_usdt: Decimal
    trader_spread_usdt: Decimal
    service_fee_usdt: Decimal = ZERO_USDT
    total_user_usdt: Decimal = ZERO_USDT
    trader_reward_usdt: Decimal = ZERO_USDT
    platform_net_fee_usdt: Decimal = ZERO_USDT
    trader_collateral_usdt: Decimal = ZERO_USDT


@dataclass(frozen=True, slots=True)
class RecalculatedSettlement:
    """Worst-rate slippage recalculation result for overdue Resolved_Paid disputes."""

    rate_effective: Decimal
    recalculated_usdt: Decimal
    delta_usdt: Decimal
    platform_fee_usdt: Decimal
    merchant_payout_usdt: Decimal
    trader_spread_usdt: Decimal


def calculate_order_amounts(
    *,
    amount_rub: Decimal,
    exchange_rate: Decimal,
    platform_spread: Decimal,
    merchant_fee_rate: Decimal = Decimal("0.015000"),
    trader_spread_rate: Decimal = ZERO_USDT,
    service_fee_rate: Decimal | None = None,
    trader_reward_rate: Decimal | None = None,
) -> OrderFinancials:
    """Compute locked rate, USDT escrow amount, platform fee, and trader spread/reward."""
    if amount_rub <= Decimal("0"):
        raise ValueError("amount_rub must be positive")
    if exchange_rate <= Decimal("0"):
        raise ValueError("exchange_rate must be positive")

    normalized_rub = quantize_rub(amount_rub)
    rate_locked = quantize_usdt(exchange_rate + platform_spread)
    if rate_locked <= ZERO_USDT:
        raise ValueError("rate_locked must be positive")

    fee_rate = service_fee_rate if service_fee_rate is not None else merchant_fee_rate
    reward_rate = (
        trader_reward_rate if trader_reward_rate is not None else trader_spread_rate
    )

    amount_usdt = quantize_usdt(normalized_rub / rate_locked)
    service_fee_usdt = quantize_usdt(amount_usdt * fee_rate)
    total_user_usdt = amount_usdt + service_fee_usdt
    trader_reward_usdt = quantize_usdt(amount_usdt * reward_rate)
    platform_net_fee_usdt = quantize_usdt(service_fee_usdt - trader_reward_usdt)

    merchant_payout_usdt = amount_usdt - service_fee_usdt

    return OrderFinancials(
        amount_rub=normalized_rub,
        rate_locked=rate_locked,
        amount_usdt=amount_usdt,
        platform_fee_usdt=service_fee_usdt,
        merchant_payout_usdt=merchant_payout_usdt,
        trader_spread_usdt=trader_reward_usdt,
        service_fee_usdt=service_fee_usdt,
        total_user_usdt=total_user_usdt,
        trader_reward_usdt=trader_reward_usdt,
        platform_net_fee_usdt=platform_net_fee_usdt,
        trader_collateral_usdt=amount_usdt,
    )


def recalculate_expired_paid(
    *,
    amount_rub: Decimal,
    rate_locked: Decimal,
    rate_actual: Decimal,
    frozen_usdt: Decimal,
    merchant_fee_rate: Decimal,
    trader_spread_rate: Decimal,
) -> RecalculatedSettlement:
    """Recalculate overdue settlement using min(rate_locked, rate_actual) against trader."""
    if rate_actual <= Decimal("0") or rate_locked <= Decimal("0"):
        raise ValueError("rates must be positive")

    rate_effective = min(rate_locked, rate_actual)
    recalculated_usdt = quantize_usdt(quantize_rub(amount_rub) / rate_effective)
    delta_usdt = max(ZERO_USDT, recalculated_usdt - frozen_usdt)
    platform_fee_usdt = quantize_usdt(recalculated_usdt * merchant_fee_rate)
    merchant_payout_usdt = recalculated_usdt - platform_fee_usdt
    trader_spread_usdt = quantize_usdt(recalculated_usdt * trader_spread_rate)

    return RecalculatedSettlement(
        rate_effective=rate_effective,
        recalculated_usdt=recalculated_usdt,
        delta_usdt=delta_usdt,
        platform_fee_usdt=platform_fee_usdt,
        merchant_payout_usdt=merchant_payout_usdt,
        trader_spread_usdt=trader_spread_usdt,
    )

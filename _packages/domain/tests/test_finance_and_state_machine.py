"""Unit tests for Decimal financial math, rounding, and order state machine."""

from __future__ import annotations

from decimal import Decimal

import pytest
from p2p_domain.enums import OrderStatus
from p2p_domain.exceptions import InvalidOrderStateError
from p2p_domain.finance import calculate_order_amounts, recalculate_expired_paid
from p2p_domain.security import compute_hmac_sha256, verify_hmac_signature
from p2p_domain.state_machine import assert_transition_allowed


def test_calculate_order_amounts_preserves_exact_usdt_sum() -> None:
    fin = calculate_order_amounts(
        amount_rub=Decimal("5000.00"),
        exchange_rate=Decimal("90.000000"),
        platform_spread=Decimal("2.500000"),
        merchant_fee_rate=Decimal("0.025000"),
        trader_spread_rate=Decimal("0.015000"),
    )

    assert fin.rate_locked == Decimal("92.500000")
    assert fin.amount_usdt == Decimal("54.054054")
    assert fin.platform_fee_usdt + fin.merchant_payout_usdt == fin.amount_usdt
    assert fin.trader_spread_usdt == Decimal("0.810811")


def test_calculate_order_amounts_c2b_model() -> None:
    fin = calculate_order_amounts(
        amount_rub=Decimal("5000.00"),
        exchange_rate=Decimal("90.000000"),
        platform_spread=Decimal("2.500000"),
        service_fee_rate=Decimal("0.020000"),
        trader_reward_rate=Decimal("0.010000"),
    )

    assert fin.rate_locked == Decimal("92.500000")
    assert fin.amount_usdt == Decimal("54.054054")
    assert fin.service_fee_usdt == Decimal("1.081081")
    assert fin.total_user_usdt == Decimal("55.135135")
    assert fin.trader_reward_usdt == Decimal("0.540541")
    assert fin.platform_net_fee_usdt == Decimal("0.540540")
    assert fin.trader_collateral_usdt == fin.amount_usdt
    assert fin.total_user_usdt == fin.amount_usdt + fin.service_fee_usdt


def test_recalculate_expired_paid_uses_worst_rate_for_trader() -> None:
    recalc = recalculate_expired_paid(
        amount_rub=Decimal("5000.00"),
        rate_locked=Decimal("92.500000"),
        rate_actual=Decimal("88.000000"),
        frozen_usdt=Decimal("54.054054"),
        merchant_fee_rate=Decimal("0.020000"),
        trader_spread_rate=Decimal("0.010000"),
    )

    assert recalc.rate_effective == Decimal("88.000000")
    assert recalc.recalculated_usdt == Decimal("56.818182")
    assert recalc.delta_usdt == Decimal("2.764128")
    assert (
        recalc.platform_fee_usdt + recalc.merchant_payout_usdt
        == recalc.recalculated_usdt
    )


def test_recalculate_expired_paid_ignores_favorable_rate_move() -> None:
    recalc = recalculate_expired_paid(
        amount_rub=Decimal("5000.00"),
        rate_locked=Decimal("92.500000"),
        rate_actual=Decimal("96.000000"),
        frozen_usdt=Decimal("54.054054"),
        merchant_fee_rate=Decimal("0.020000"),
        trader_spread_rate=Decimal("0.010000"),
    )

    assert recalc.rate_effective == Decimal("92.500000")
    assert recalc.delta_usdt == Decimal("0.000000")


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (OrderStatus.CREATED, OrderStatus.PROCESSING),
        (OrderStatus.CREATED, OrderStatus.EXPIRED),
        (OrderStatus.PROCESSING, OrderStatus.CREATED),
        (OrderStatus.PROCESSING, OrderStatus.AWAITING_RECEIPT),
        (OrderStatus.PROCESSING, OrderStatus.PAID),
        (OrderStatus.PROCESSING, OrderStatus.ON_HOLD),
        (OrderStatus.AWAITING_RECEIPT, OrderStatus.PAID),
        (OrderStatus.AWAITING_RECEIPT, OrderStatus.ON_HOLD),
        (OrderStatus.ON_HOLD, OrderStatus.PAID),
        (OrderStatus.ON_HOLD, OrderStatus.DISPUTE),
        (OrderStatus.PAID, OrderStatus.DISPUTE),
        (OrderStatus.EXPIRED, OrderStatus.DISPUTE),
        (OrderStatus.DISPUTE, OrderStatus.PAID),
        (OrderStatus.DISPUTE, OrderStatus.CANCELED),
    ],
)
def test_allowed_state_transitions(current: OrderStatus, target: OrderStatus) -> None:
    assert_transition_allowed(current, target)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (OrderStatus.CREATED, OrderStatus.PAID),
        (OrderStatus.ON_HOLD, OrderStatus.CANCELED),
        (OrderStatus.ON_HOLD, OrderStatus.EXPIRED),
        (OrderStatus.CANCELED, OrderStatus.PAID),
        (OrderStatus.EXPIRED, OrderStatus.PAID),
    ],
)
def test_forbidden_state_transitions_raise(
    current: OrderStatus, target: OrderStatus
) -> None:
    with pytest.raises(InvalidOrderStateError):
        assert_transition_allowed(current, target)


def test_hmac_signature_verification() -> None:
    raw = b'{"merchant_order_id":"m-1","amount_rub":"5000.00"}'
    sig = compute_hmac_sha256("secret-key", raw)
    assert verify_hmac_signature("secret-key", raw, sig) is True
    assert verify_hmac_signature("secret-key", raw, "0" * 64) is False


def test_trc20_blockchain_validation_and_fees() -> None:
    """Verify TRC-20 USDT contract address checking, validation, and energy burn estimation."""
    from p2p_domain.blockchain import (
        USDT_TRC20_CONTRACT_MAINNET,
        estimate_trc20_transfer_fee_sun,
        is_usdt_trc20_contract,
        is_valid_trc20_address,
        sun_to_trx,
    )

    assert is_valid_trc20_address("TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t") is True
    assert is_valid_trc20_address("TFakeAddress123") is False
    assert is_valid_trc20_address("0x1234567890abcdef") is False
    assert is_valid_trc20_address("") is False

    assert is_usdt_trc20_contract(USDT_TRC20_CONTRACT_MAINNET) is True
    assert is_usdt_trc20_contract("TR7FakeContract") is False
    assert (
        is_usdt_trc20_contract(
            "TCustomContract123", expected_contract="TCustomContract123"
        )
        is True
    )
    assert (
        is_usdt_trc20_contract(
            USDT_TRC20_CONTRACT_MAINNET, expected_contract="TCustomContract123"
        )
        is False
    )

    fee_sun = estimate_trc20_transfer_fee_sun(
        energy_required=32_000, sun_per_energy=420
    )
    assert fee_sun == 13_440_000
    fee_trx = sun_to_trx(fee_sun)
    assert fee_trx == Decimal("13.44")

    from p2p_domain.blockchain import (
        DEFAULT_TRC20_ENERGY_NEW_ACCOUNT,
        DEFAULT_TRC20_ENERGY_REQUIRED,
        calculate_energy_savings,
    )

    savings_standard = calculate_energy_savings(DEFAULT_TRC20_ENERGY_REQUIRED)
    assert savings_standard.burn_trx == Decimal("13.44")
    assert savings_standard.rent_trx == Decimal("2.56")
    assert savings_standard.savings_trx == Decimal("10.88")
    assert savings_standard.savings_percent == Decimal("80.95")

    savings_new_acc = calculate_energy_savings(DEFAULT_TRC20_ENERGY_NEW_ACCOUNT)
    assert savings_new_acc.burn_trx == Decimal("27.3")
    assert savings_new_acc.rent_trx == Decimal("5.2")
    assert savings_new_acc.savings_trx == Decimal("22.1")
    assert savings_new_acc.savings_percent == Decimal("80.95")

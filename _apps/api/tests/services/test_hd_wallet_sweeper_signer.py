"""Unit and service tests for BIP-44 HD Wallet, TRC-20 Sweeper, and Hot Wallet Signer."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from p2p_api.core.config import Settings
from p2p_api.db.models import AuditLog, User, Withdrawal
from p2p_api.services.hd_wallet import (
    allocate_user_deposit_address,
    derive_user_deposit_private_key,
)
from p2p_api.services.ledger import get_or_create_account
from p2p_api.services.sweeper import TronSweeperService
from p2p_api.services.tron_signer import TronSignerService
from p2p_domain.blockchain import (
    derive_tron_address_from_mnemonic,
    is_valid_trc20_address,
)
from p2p_domain.enums import AccountType, OwnerType, WithdrawalStatus
from p2p_domain.exceptions import (
    InvalidOrderStateError,
    InvalidPayloadError,
    WithdrawalPolicyError,
)
from sqlalchemy import select

TEST_MNEMONIC = "abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon about"
HOT_WALLET_ADDRESS = "TUEZSdKsoDHQMeZwihtdoBiN46zxhGWYdH"


@pytest.mark.anyio
async def test_hd_wallet_allocates_deterministic_addresses_and_derives_keys(
    test_env,
) -> None:
    settings = Settings(
        environment="local",
        tron_hd_wallet_mnemonic=TEST_MNEMONIC,
    )

    u1 = User(telegram_id=910001, role="user")
    u2 = User(telegram_id=910002, role="user")
    test_env.async_session.add(u1)
    test_env.async_session.add(u2)
    await test_env.async_session.commit()

    addr1 = await allocate_user_deposit_address(
        test_env.async_session, user=u1, settings=settings
    )
    addr1_again = await allocate_user_deposit_address(
        test_env.async_session, user=u1, settings=settings
    )
    addr2 = await allocate_user_deposit_address(
        test_env.async_session, user=u2, settings=settings
    )

    assert addr1 == addr1_again
    assert addr1 == derive_tron_address_from_mnemonic(TEST_MNEMONIC, 0)
    assert addr2 == derive_tron_address_from_mnemonic(TEST_MNEMONIC, 1)
    assert u1.deposit_account_index == 0
    assert u2.deposit_account_index == 1
    assert is_valid_trc20_address(addr1)
    assert is_valid_trc20_address(addr2)

    priv1 = derive_user_deposit_private_key(u1, settings=settings)
    priv2 = derive_user_deposit_private_key(u2, settings=settings)
    assert len(priv1) == 64
    assert len(priv2) == 64
    assert priv1 != priv2


@pytest.mark.anyio
async def test_hd_wallet_production_requires_mnemonic(test_env) -> None:
    settings = Settings(
        environment="production",
        tron_hd_wallet_mnemonic=None,
    )
    u = User(telegram_id=910003, role="user")
    test_env.async_session.add(u)
    await test_env.async_session.commit()

    with pytest.raises(InvalidPayloadError, match="HD Wallet mnemonic"):
        await allocate_user_deposit_address(
            test_env.async_session, user=u, settings=settings
        )


@pytest.mark.anyio
async def test_sweeper_skips_dust_tops_up_gas_and_sweeps_usdt(test_env) -> None:
    settings = Settings(
        environment="local",
        tron_hd_wallet_mnemonic=TEST_MNEMONIC,
        tron_hot_wallet_address=HOT_WALLET_ADDRESS,
        tron_hot_wallet_private_key="0" * 64,
        tron_sweeper_min_usdt=Decimal("10.000000"),
        tron_sweeper_min_trx_for_fee=Decimal("5.000000"),
        tron_sweeper_gas_trx=Decimal("15.000000"),
        tron_signer_mock=True,
    )

    u_dust = User(telegram_id=920001, role="user")
    u_needs_gas = User(telegram_id=920002, role="user")
    u_ready = User(telegram_id=920003, role="user")
    test_env.async_session.add(u_dust)
    test_env.async_session.add(u_needs_gas)
    test_env.async_session.add(u_ready)
    await test_env.async_session.commit()

    addr_dust = await allocate_user_deposit_address(
        test_env.async_session, user=u_dust, settings=settings
    )
    addr_gas = await allocate_user_deposit_address(
        test_env.async_session, user=u_needs_gas, settings=settings
    )
    addr_ready = await allocate_user_deposit_address(
        test_env.async_session, user=u_ready, settings=settings
    )

    signer = TronSignerService(settings)
    signer.get_trc20_balance = AsyncMock(
        side_effect=lambda addr: {
            addr_dust: Decimal("5.000000"),
            addr_gas: Decimal("50.000000"),
            addr_ready: Decimal("120.000000"),
        }[addr]
    )
    signer.get_trx_balance = AsyncMock(
        side_effect=lambda addr: {
            addr_dust: Decimal("0.000000"),
            addr_gas: Decimal("1.000000"),
            addr_ready: Decimal("20.000000"),
        }[addr]
    )

    sweeper = TronSweeperService(settings, signer=signer)
    results = await sweeper.sweep_all_deposits(test_env.async_session)

    by_user = {r.user_id: r for r in results}
    assert by_user[u_dust.id].action == "skipped_below_min"
    assert by_user[u_dust.id].tx_hash is None

    assert by_user[u_needs_gas.id].action == "gas_topup"
    assert by_user[u_needs_gas.id].tx_hash is not None
    assert by_user[u_needs_gas.id].tx_hash.startswith("mock_trx_")

    assert by_user[u_ready.id].action == "swept"
    assert by_user[u_ready.id].tx_hash is not None
    assert by_user[u_ready.id].tx_hash.startswith("mock_trc20_")

    audit_rows = (
        (
            await test_env.async_session.execute(
                select(AuditLog).where(AuditLog.action == "tron.deposit_swept")
            )
        )
        .scalars()
        .all()
    )
    assert len(audit_rows) == 1


@pytest.mark.anyio
async def test_tron_signer_automated_payout_and_safety_limits(test_env) -> None:
    settings = Settings(
        environment="local",
        tron_hot_wallet_address=HOT_WALLET_ADDRESS,
        tron_hot_wallet_private_key="0" * 64,
        tron_signer_enabled=True,
        tron_signer_mock=True,
        tron_signer_max_single_usdt=Decimal("500.000000"),
        tron_signer_daily_limit_usdt=Decimal("700.000000"),
    )

    user_id = uuid4()
    frozen_acc = await get_or_create_account(
        test_env.async_session,
        account_type=AccountType.USER_FROZEN,
        owner_type=OwnerType.USER,
        owner_id=user_id,
    )
    frozen_acc.balance_usdt = Decimal("1500.000000")

    target_addr = derive_tron_address_from_mnemonic(TEST_MNEMONIC, 5)
    w_ok = Withdrawal(
        owner_type=OwnerType.USER.value,
        owner_id=user_id,
        target_address=target_addr,
        amount_usdt=Decimal("400.000000"),
        network_fee_usdt=Decimal("1.500000"),
        status=WithdrawalStatus.PENDING.value,
    )
    w_over_single = Withdrawal(
        owner_type=OwnerType.USER.value,
        owner_id=user_id,
        target_address=target_addr,
        amount_usdt=Decimal("600.000000"),
        network_fee_usdt=Decimal("1.500000"),
        status=WithdrawalStatus.PENDING.value,
    )
    w_over_daily = Withdrawal(
        owner_type=OwnerType.USER.value,
        owner_id=user_id,
        target_address=target_addr,
        amount_usdt=Decimal("400.000000"),
        network_fee_usdt=Decimal("1.500000"),
        status=WithdrawalStatus.PENDING.value,
    )
    test_env.async_session.add(w_ok)
    test_env.async_session.add(w_over_single)
    test_env.async_session.add(w_over_daily)
    await test_env.async_session.commit()

    signer = TronSignerService(settings)
    res_ok = await signer.process_withdrawal_payout(
        test_env.async_session, withdrawal_id=w_ok.id
    )
    assert res_ok.tx_hash.startswith("mock_trc20_")
    await test_env.async_session.refresh(w_ok)
    assert w_ok.status == WithdrawalStatus.COMPLETED.value

    with pytest.raises(WithdrawalPolicyError, match="single payout limit"):
        await signer.process_withdrawal_payout(
            test_env.async_session, withdrawal_id=w_over_single.id
        )

    with pytest.raises(WithdrawalPolicyError, match="Daily signer payout limit"):
        await signer.process_withdrawal_payout(
            test_env.async_session, withdrawal_id=w_over_daily.id
        )


@pytest.mark.anyio
async def test_tron_signer_blocks_when_circuit_breaker_active(test_env) -> None:
    settings = Settings(environment="local", tron_signer_mock=True)
    mock_redis = AsyncMock()
    mock_redis.get = AsyncMock(return_value="1")

    signer = TronSignerService(settings, redis_client=mock_redis)
    with pytest.raises(InvalidOrderStateError, match="Circuit breaker is active"):
        await signer.process_withdrawal_payout(
            test_env.async_session, withdrawal_id=uuid4()
        )

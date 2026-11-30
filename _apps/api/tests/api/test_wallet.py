"""Tests for User Wallet API: balances, TRC-20 address, 2FA lifecycle, whitelist, and withdrawals."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from conftest import TestEnv, assert_ledger_zero_sum
from p2p_api.db.models import AccountType, OwnerType, User
from p2p_api.services.ledger import get_or_create_account
from p2p_domain.blockchain import is_valid_trc20_address
from p2p_domain.security import compute_totp
from tronpy.keys import PrivateKey


@pytest.mark.anyio
async def test_wallet_balance_and_deposit_address_flow(test_env: TestEnv) -> None:
    reg_resp = test_env.client.post(
        "/v1/auth/register",
        json={
            "telegram_id": 111222333,
            "telegram_username": "wallet_user",
            "role": "user",
        },
    )
    assert reg_resp.status_code == 201
    user_id = UUID(reg_resp.json()["user"]["id"])
    token = reg_resp.json()["access_token"]
    auth_headers = {"Authorization": f"Bearer {token}"}

    bal_resp = test_env.client.get("/v1/wallet/balance", headers=auth_headers)
    assert bal_resp.status_code == 200
    bal_data = bal_resp.json()
    assert bal_data["available_usdt"] == "0.000000"
    assert bal_data["frozen_usdt"] == "0.000000"
    assert bal_data["is_2fa_enabled"] is False
    assert bal_data["deposit_trc20_address"] is None

    bal_alias = test_env.client.get("/v1/wallet/balances", headers=auth_headers)
    assert bal_alias.status_code == 200
    assert bal_alias.json() == bal_data

    dep_resp = test_env.client.post("/v1/wallet/deposit/address", headers=auth_headers)
    assert dep_resp.status_code == 200
    dep_data = dep_resp.json()
    assert is_valid_trc20_address(dep_data["address"])
    assert dep_data["currency"] == "USDT"
    assert dep_data["network"] == "TRC20"

    dep_resp2 = test_env.client.post("/v1/wallet/deposit/address", headers=auth_headers)
    assert dep_resp2.status_code == 200
    assert dep_resp2.json()["address"] == dep_data["address"]

    user_avail = await get_or_create_account(
        test_env.async_session,
        account_type=AccountType.USER_AVAILABLE,
        owner_type=OwnerType.USER,
        owner_id=user_id,
    )
    user_avail.balance_usdt = Decimal("350.000000")
    await test_env.async_session.commit()

    bal_updated = test_env.client.get("/v1/wallet/balance", headers=auth_headers)
    assert bal_updated.status_code == 200
    assert bal_updated.json()["available_usdt"] == "350.000000"
    assert bal_updated.json()["deposit_trc20_address"] == dep_data["address"]


@pytest.mark.anyio
async def test_wallet_2fa_and_whitelist_flow(test_env: TestEnv) -> None:
    reg_resp = test_env.client.post(
        "/v1/auth/register",
        json={
            "telegram_id": 444555666,
            "telegram_username": "security_user",
            "role": "user",
        },
    )
    assert reg_resp.status_code == 201
    token = reg_resp.json()["access_token"]
    auth_headers = {"Authorization": f"Bearer {token}"}

    setup_resp = test_env.client.post("/v1/wallet/2fa/setup", headers=auth_headers)
    assert setup_resp.status_code == 200
    setup_data = setup_resp.json()
    assert "secret" in setup_data
    assert "otpauth://" in setup_data["provisioning_uri"]
    secret = setup_data["secret"]

    bad_enable = test_env.client.post(
        "/v1/wallet/2fa/enable",
        headers=auth_headers,
        json={"totp_code": "000000"},
    )
    assert bad_enable.status_code == 403

    valid_code = compute_totp(secret)
    enable_resp = test_env.client.post(
        "/v1/wallet/2fa/enable",
        headers=auth_headers,
        json={"totp_code": valid_code},
    )
    assert enable_resp.status_code == 200
    assert enable_resp.json()["is_2fa_enabled"] is True

    target_addr = PrivateKey.random().public_key.to_base58check_address()

    no_2fa_resp = test_env.client.post(
        "/v1/wallet/whitelist",
        headers=auth_headers,
        json={"address": target_addr},
    )
    assert no_2fa_resp.status_code == 403

    code_now = compute_totp(secret)
    bad_addr_resp = test_env.client.post(
        "/v1/wallet/whitelist",
        headers={**auth_headers, "X-2FA-Code": code_now},
        json={"address": "InvalidAddressFormat"},
    )
    assert bad_addr_resp.status_code == 422

    code_now2 = compute_totp(secret)
    wl_ok = test_env.client.post(
        "/v1/wallet/whitelist",
        headers={**auth_headers, "X-2FA-Code": code_now2},
        json={"address": target_addr},
    )
    assert wl_ok.status_code == 200
    wl_data = wl_ok.json()
    assert wl_data["withdrawal_whitelist_address"] == target_addr
    assert "whitelist_unlock_at" in wl_data


@pytest.mark.anyio
async def test_wallet_withdrawal_lifecycle(test_env: TestEnv) -> None:
    reg_resp = test_env.client.post(
        "/v1/auth/register",
        json={
            "telegram_id": 777888999,
            "telegram_username": "withdraw_user",
            "role": "user",
        },
    )
    assert reg_resp.status_code == 201
    user_id = UUID(reg_resp.json()["user"]["id"])
    token = reg_resp.json()["access_token"]
    auth_headers = {"Authorization": f"Bearer {token}"}

    user_avail = await get_or_create_account(
        test_env.async_session,
        account_type=AccountType.USER_AVAILABLE,
        owner_type=OwnerType.USER,
        owner_id=user_id,
    )
    user_avail.balance_usdt = Decimal("500.000000")
    await test_env.async_session.commit()

    setup_resp = test_env.client.post("/v1/wallet/2fa/setup", headers=auth_headers)
    secret = setup_resp.json()["secret"]
    test_env.client.post(
        "/v1/wallet/2fa/enable",
        headers=auth_headers,
        json={"totp_code": compute_totp(secret)},
    )

    from sqlalchemy import select

    target_addr = PrivateKey.random().public_key.to_base58check_address()
    user_row = (
        await test_env.async_session.execute(select(User).where(User.id == user_id))
    ).scalar_one()
    assert user_row is not None
    user_row.whitelist_address = target_addr
    user_row.whitelist_unlock_at = datetime.now(UTC) - timedelta(hours=1)
    await test_env.async_session.commit()

    code = compute_totp(secret)
    missing_idem = test_env.client.post(
        "/v1/wallet/withdraw",
        headers={**auth_headers, "X-2FA-Code": code},
        json={"target_address": target_addr, "amount_usdt": "100.000000"},
    )
    assert missing_idem.status_code == 400

    code = compute_totp(secret)
    below_min = test_env.client.post(
        "/v1/wallet/withdraw",
        headers={
            **auth_headers,
            "Idempotency-Key": "withdraw-idem-1",
            "X-2FA-Code": code,
        },
        json={"target_address": target_addr, "amount_usdt": "10.000000"},
    )
    assert below_min.status_code == 422

    code = compute_totp(secret)
    withdraw_ok = test_env.client.post(
        "/v1/wallet/withdraw",
        headers={
            **auth_headers,
            "Idempotency-Key": "withdraw-idem-2",
            "X-2FA-Code": code,
        },
        json={"target_address": target_addr, "amount_usdt": "100.000000"},
    )
    assert withdraw_ok.status_code == 201
    w_data = withdraw_ok.json()
    assert w_data["status"] == "pending"
    assert w_data["amount_usdt"] == "100.000000"
    assert w_data["target_address"] == target_addr

    await test_env.async_session.refresh(user_avail)
    assert user_avail.balance_usdt == Decimal("400.000000")
    user_frozen = await get_or_create_account(
        test_env.async_session,
        account_type=AccountType.USER_FROZEN,
        owner_type=OwnerType.USER,
        owner_id=user_id,
    )
    assert user_frozen.balance_usdt == Decimal("100.000000")
    assert_ledger_zero_sum(test_env.sync_session)

    list_resp = test_env.client.get("/v1/wallet/withdrawals", headers=auth_headers)
    assert list_resp.status_code == 200
    withdrawals = list_resp.json()
    assert len(withdrawals) == 1
    assert withdrawals[0]["withdrawal_id"] == w_data["withdrawal_id"]

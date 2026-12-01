"""Tests for Telegram @send (Crypto Bot / Crypto Pay API) integration."""

from __future__ import annotations

import json
from decimal import Decimal
from uuid import UUID

import pytest
from conftest import TestEnv, assert_ledger_zero_sum
from p2p_api.db.models import AccountType, OwnerType
from p2p_api.services.ledger import get_or_create_account
from p2p_domain.crypto_pay import compute_crypto_pay_signature
from p2p_domain.security import compute_totp


@pytest.mark.anyio
async def test_crypto_pay_invoice_creation(test_env: TestEnv) -> None:
    # 1. Register a user
    reg_resp = test_env.client.post(
        "/v1/auth/register",
        json={
            "telegram_id": 777111222,
            "telegram_username": "crypto_pay_user",
            "role": "user",
        },
    )
    assert reg_resp.status_code == 201
    token = reg_resp.json()["access_token"]
    auth_headers = {"Authorization": f"Bearer {token}"}

    # 2. Create invoice
    inv_resp = test_env.client.post(
        "/v1/wallet/crypto-pay/invoice",
        headers=auth_headers,
        json={"amount_usdt": "50.000000", "description": "Top-up balance"},
    )
    assert inv_resp.status_code == 201
    data = inv_resp.json()
    assert data["amount_usdt"] == "50.000000"
    assert data["asset"] == "USDT"
    assert "pay_url" in data
    assert "bot_invoice_url" in data
    assert data["invoice_id"] > 0

    # 3. Validation error on non-positive amount
    bad_resp = test_env.client.post(
        "/v1/wallet/crypto-pay/invoice",
        headers=auth_headers,
        json={"amount_usdt": "0.000000"},
    )
    assert bad_resp.status_code == 400


@pytest.mark.anyio
async def test_crypto_pay_webhook_deposit_flow(test_env: TestEnv) -> None:
    # 1. Register a user
    reg_resp = test_env.client.post(
        "/v1/auth/register",
        json={
            "telegram_id": 888111222,
            "telegram_username": "webhook_user",
            "role": "user",
        },
    )
    assert reg_resp.status_code == 201
    user_id = UUID(reg_resp.json()["user"]["id"])
    token = reg_resp.json()["access_token"]
    auth_headers = {"Authorization": f"Bearer {token}"}

    # Verify initial balance is 0
    bal_resp = test_env.client.get("/v1/wallet/balance", headers=auth_headers)
    assert bal_resp.json()["available_usdt"] == "0.000000"

    # Configure Crypto Pay settings with a specific token
    test_env.settings.crypto_pay_api_token = "test_webhook_secret_token"
    test_env.settings.crypto_pay_mock = False

    webhook_payload = {
        "update_id": 1001,
        "update_type": "invoice_paid",
        "request_date": "2026-03-01T12:00:00Z",
        "payload": {
            "invoice_id": 123456,
            "hash": "inv_hash_123456",
            "asset": "USDT",
            "amount": "150.000000",
            "status": "paid",
            "payload": str(user_id),
        },
    }
    raw_body = json.dumps(webhook_payload).encode("utf-8")

    # 2. Test invalid signature rejection
    bad_sig_resp = test_env.client.post(
        "/v1/webhooks/crypto-pay",
        content=raw_body,
        headers={
            "Content-Type": "application/json",
            "crypto-pay-api-signature": "bad_signature_hex",
        },
    )
    assert bad_sig_resp.status_code == 401

    # 3. Test valid signature processing
    valid_sig = compute_crypto_pay_signature("test_webhook_secret_token", raw_body)
    ok_resp = test_env.client.post(
        "/v1/webhooks/crypto-pay",
        content=raw_body,
        headers={
            "Content-Type": "application/json",
            "crypto-pay-api-signature": valid_sig,
        },
    )
    assert ok_resp.status_code == 200
    res_data = ok_resp.json()
    assert res_data["ok"] is True
    assert res_data["processed"] is True
    assert res_data["amount_usdt"] == "150.000000"

    # Verify user available balance increased to 150.000000
    bal_after = test_env.client.get("/v1/wallet/balance", headers=auth_headers)
    assert bal_after.json()["available_usdt"] == "150.000000"

    # 4. Idempotency test: send same webhook again
    dup_resp = test_env.client.post(
        "/v1/webhooks/crypto-pay",
        content=raw_body,
        headers={
            "Content-Type": "application/json",
            "crypto-pay-api-signature": valid_sig,
        },
    )
    assert dup_resp.status_code == 200
    assert dup_resp.json()["processed"] is False

    # Balance must not double
    bal_dup = test_env.client.get("/v1/wallet/balance", headers=auth_headers)
    assert bal_dup.json()["available_usdt"] == "150.000000"

    # Zero-sum ledger invariant check
    assert_ledger_zero_sum(test_env.sync_session)


@pytest.mark.anyio
async def test_crypto_pay_payout_flow(test_env: TestEnv) -> None:
    # 1. Register a user
    reg_resp = test_env.client.post(
        "/v1/auth/register",
        json={
            "telegram_id": 999111222,
            "telegram_username": "payout_user",
            "role": "user",
        },
    )
    assert reg_resp.status_code == 201
    user_id = UUID(reg_resp.json()["user"]["id"])
    token = reg_resp.json()["access_token"]
    auth_headers = {"Authorization": f"Bearer {token}"}

    # Fund the user account with 200 USDT
    user_avail = await get_or_create_account(
        test_env.async_session,
        account_type=AccountType.USER_AVAILABLE,
        owner_type=OwnerType.USER,
        owner_id=user_id,
    )
    user_avail.balance_usdt = Decimal("200.000000")
    await test_env.async_session.commit()

    # 2. Request payout of 75 USDT
    payout_resp = test_env.client.post(
        "/v1/wallet/crypto-pay/payout",
        headers={
            **auth_headers,
            "Idempotency-Key": "crypto_pay_payout_test_01",
        },
        json={
            "amount_usdt": "75.000000",
            "telegram_id": 999111222,
        },
    )
    assert payout_resp.status_code == 201
    payout_data = payout_resp.json()
    assert payout_data["status"] == "completed"
    assert payout_data["amount_usdt"] == "75.000000"
    assert payout_data["user_id"] == 999111222

    # Verify balance was debited by 75 USDT (200 - 75 = 125)
    bal_after = test_env.client.get("/v1/wallet/balance", headers=auth_headers)
    assert bal_after.json()["available_usdt"] == "125.000000"

    # 3. Test 2FA enforcement if user enables 2FA
    setup_resp = test_env.client.post("/v1/wallet/2fa/setup", headers=auth_headers)
    secret = setup_resp.json()["secret"]
    valid_totp = compute_totp(secret)
    enable_resp = test_env.client.post(
        "/v1/wallet/2fa/enable",
        headers=auth_headers,
        json={"totp_code": valid_totp},
    )
    assert enable_resp.status_code == 200

    # Payout without 2FA code should be rejected
    no_2fa_resp = test_env.client.post(
        "/v1/wallet/crypto-pay/payout",
        headers={
            **auth_headers,
            "Idempotency-Key": "crypto_pay_payout_test_02",
        },
        json={
            "amount_usdt": "25.000000",
        },
    )
    assert no_2fa_resp.status_code == 403

    # Payout with valid 2FA code succeeds
    fresh_totp = compute_totp(secret)
    with_2fa_resp = test_env.client.post(
        "/v1/wallet/crypto-pay/payout",
        headers={
            **auth_headers,
            "Idempotency-Key": "crypto_pay_payout_test_03",
            "X-2FA-Code": fresh_totp,
        },
        json={
            "amount_usdt": "25.000000",
        },
    )
    assert with_2fa_resp.status_code == 201
    assert with_2fa_resp.json()["amount_usdt"] == "25.000000"

    # Balance now 125 - 25 = 100 USDT
    bal_after_2fa = test_env.client.get("/v1/wallet/balance", headers=auth_headers)
    assert bal_after_2fa.json()["available_usdt"] == "100.000000"

    # Zero-sum ledger check
    assert_ledger_zero_sum(test_env.sync_session)


@pytest.mark.anyio
async def test_crypto_pay_status_endpoint(test_env: TestEnv) -> None:
    reg_resp = test_env.client.post(
        "/v1/auth/register",
        json={
            "telegram_id": 555444333,
            "telegram_username": "status_user",
            "role": "user",
        },
    )
    token = reg_resp.json()["access_token"]
    auth_headers = {"Authorization": f"Bearer {token}"}

    status_resp = test_env.client.get(
        "/v1/wallet/crypto-pay/status", headers=auth_headers
    )
    assert status_resp.status_code == 200
    data = status_resp.json()
    assert "bot_username" in data
    assert "app_name" in data
    assert isinstance(data["balances"], list)

"""Tests for User and Auth flows: Telegram WebApp login, JWT lifecycle, QR parsing, and Order lifecycle."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from conftest import TestEnv, assert_ledger_zero_sum
from p2p_api.db.models import (
    AccountType,
    DisputeVerdict,
    OrderStatus,
    OwnerType,
    Trader,
    TraderBankAccount,
    User,
)
from p2p_api.services.ledger import get_or_create_account
from p2p_api.services.orders import resolve_dispute
from p2p_domain.security import compute_totp, generate_totp_secret


def test_auth_register_login_and_refresh_flow(test_env: TestEnv) -> None:
    # 1. Register new user
    reg_resp = test_env.client.post(
        "/v1/auth/register",
        json={
            "telegram_id": 999111222,
            "telegram_username": "test_alice",
            "role": "user",
            "password": "SecurePassword123!",
        },
    )
    assert reg_resp.status_code == 201
    data = reg_resp.json()
    assert "access_token" in data
    assert "refresh_token" in data
    assert data["user"]["telegram_username"] == "test_alice"
    assert data["user"]["role"] == "user"

    refresh_token = data["refresh_token"]

    # 2. Duplicate registration -> 409 Conflict
    dup_resp = test_env.client.post(
        "/v1/auth/register",
        json={
            "telegram_id": 999111222,
            "telegram_username": "test_alice",
        },
    )
    assert dup_resp.status_code == 409

    # 3. Login with registered telegram_id
    login_resp = test_env.client.post(
        "/v1/auth/login",
        json={
            "telegram_id": 999111222,
            "password": "SecurePassword123!",
        },
    )
    assert login_resp.status_code == 200
    login_data = login_resp.json()
    assert login_data["user"]["id"] == data["user"]["id"]

    # 4. Refresh token flow
    refresh_resp = test_env.client.post(
        "/v1/auth/refresh",
        headers={"X-Refresh-Token": refresh_token},
    )
    assert refresh_resp.status_code == 200
    refreshed_data = refresh_resp.json()
    assert "access_token" in refreshed_data
    assert refreshed_data["user"]["id"] == data["user"]["id"]

    # 5. Invalid refresh token -> 401 Unauthorized
    bad_refresh_resp = test_env.client.post(
        "/v1/auth/refresh",
        headers={"X-Refresh-Token": "invalid.jwt.token"},
    )
    assert bad_refresh_resp.status_code == 401


def test_auth_2fa_verification(test_env: TestEnv) -> None:
    secret = generate_totp_secret()
    user = User(
        id=uuid4(),
        telegram_id=888777666,
        telegram_username="totp_user",
        role="user",
        totp_secret=secret,
    )
    test_env.sync_session.add(user)
    test_env.sync_session.commit()

    # Login to get JWT
    login_resp = test_env.client.post(
        "/v1/auth/login",
        json={"telegram_id": 888777666},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]
    auth_headers = {"Authorization": f"Bearer {token}"}

    # Valid TOTP code
    code = compute_totp(secret)
    verify_resp = test_env.client.post(
        "/v1/auth/2fa/verify",
        headers=auth_headers,
        json={"totp_code": code},
    )
    assert verify_resp.status_code == 200
    assert verify_resp.json()["valid"] is True

    # Invalid TOTP code -> 401
    bad_verify_resp = test_env.client.post(
        "/v1/auth/2fa/verify",
        headers=auth_headers,
        json={"totp_code": "000000"},
    )
    assert bad_verify_resp.status_code == 401


@pytest.mark.anyio
async def test_user_orders_quote_creation_cancel_and_dispute(
    test_env: TestEnv,
) -> None:
    # 1. Register and authenticate user
    reg_resp = test_env.client.post(
        "/v1/auth/register",
        json={
            "telegram_id": 777666555,
            "telegram_username": "order_buyer",
            "role": "user",
        },
    )
    assert reg_resp.status_code == 201
    user_id = reg_resp.json()["user"]["id"]
    token = reg_resp.json()["access_token"]
    auth_headers = {"Authorization": f"Bearer {token}"}

    # 2. Parse QR code endpoint
    qr_str = "https://qr.nspk.ru/AD1000789XYZ01234567890123456789?type=02&bank=100000000004&sum=500000&cur=RUB"
    parse_resp = test_env.client.post(
        "/v1/user/orders/parse-qr",
        headers=auth_headers,
        json={"qr_payload": qr_str},
    )
    assert parse_resp.status_code == 200
    parse_data = parse_resp.json()
    assert parse_data["amount_rub"] == "5000.00"
    assert "qr_hash" in parse_data

    # 3. Estimate quote
    estimate_resp = test_env.client.post(
        "/v1/user/orders/estimate",
        headers=auth_headers,
        json={"amount_rub": "5000.00"},
    )
    assert estimate_resp.status_code == 200
    est_data = estimate_resp.json()
    assert est_data["amount_rub"] == "5000.00"
    assert Decimal(est_data["rate_locked"]) > Decimal("0")
    assert Decimal(est_data["total_user_usdt"]) > Decimal(est_data["order_usdt"])

    # 4. Attempt order creation with insufficient balance -> 422 INSUFFICIENT_FUNDS
    create_fail_resp = test_env.client.post(
        "/v1/user/orders/create",
        headers={**auth_headers, "Idempotency-Key": "order-user-test-1"},
        json={"qr_payload": qr_str, "amount_rub": "5000.00"},
    )
    assert create_fail_resp.status_code == 422
    assert create_fail_resp.json()["error"]["code"] == "INSUFFICIENT_FUNDS"

    # 5. Fund user available account with 200 USDT
    avail_acc = await get_or_create_account(
        test_env.async_session,
        account_type=AccountType.USER_AVAILABLE,
        owner_type=OwnerType.USER,
        owner_id=uuid4() if isinstance(user_id, str) else user_id,
    )
    # Ensure correct user_id
    from uuid import UUID

    u_uuid = UUID(user_id)
    avail_acc = await get_or_create_account(
        test_env.async_session,
        account_type=AccountType.USER_AVAILABLE,
        owner_type=OwnerType.USER,
        owner_id=u_uuid,
    )
    avail_acc.balance_usdt = Decimal("200.000000")
    await test_env.async_session.commit()

    # 6. Create order successfully
    create_ok_resp = test_env.client.post(
        "/v1/user/orders/create",
        headers={**auth_headers, "Idempotency-Key": "order-user-test-1"},
        json={"qr_payload": qr_str, "amount_rub": "5000.00"},
    )
    assert create_ok_resp.status_code == 201
    order_data = create_ok_resp.json()
    order_id = order_data["order_id"]
    assert order_data["status"] == "created"
    assert order_data["amount_rub"] == "5000.00"

    # Verify user funds were held in user_frozen
    frozen_acc = await get_or_create_account(
        test_env.async_session,
        account_type=AccountType.USER_FROZEN,
        owner_type=OwnerType.USER,
        owner_id=u_uuid,
    )
    assert frozen_acc.balance_usdt > Decimal("0.000000")

    # 7. Duplicate QR code while active -> 409 Conflict
    dup_qr_resp = test_env.client.post(
        "/v1/user/orders/create",
        headers={**auth_headers, "Idempotency-Key": "order-user-test-dup"},
        json={"qr_payload": qr_str, "amount_rub": "5000.00"},
    )
    assert dup_qr_resp.status_code == 409

    # 8. Get order details
    get_resp = test_env.client.get(
        f"/v1/user/orders/{order_id}",
        headers=auth_headers,
    )
    assert get_resp.status_code == 200
    assert get_resp.json()["order_id"] == order_id

    # 9. List orders
    list_resp = test_env.client.get("/v1/user/orders", headers=auth_headers)
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    # 10. Cancel order and verify funds unfreeze
    cancel_resp = test_env.client.post(
        f"/v1/user/orders/{order_id}/cancel",
        headers=auth_headers,
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "canceled"

    await test_env.async_session.refresh(frozen_acc)
    assert frozen_acc.balance_usdt == Decimal("0.000000")

    assert_ledger_zero_sum(test_env.sync_session)


@pytest.mark.anyio
async def test_user_order_limits_maintenance_and_pool_masking(
    test_env: TestEnv,
) -> None:
    # 1. Register & login user
    reg = test_env.client.post(
        "/v1/auth/register",
        json={"telegram_id": 123456789, "telegram_username": "limits_user"},
    )
    user_token = reg.json()["access_token"]
    user_id = UUID(reg.json()["user"]["id"])
    headers = {"Authorization": f"Bearer {user_token}", "Idempotency-Key": "k1"}

    # Register & setup trader
    trader = Trader(
        id=uuid4(),
        name="Pool Trader",
        api_key="tk_pool_trader",
        is_online=True,
    )
    test_env.sync_session.add(trader)
    test_env.sync_session.commit()
    trader_headers = {"X-Trader-Key": trader.api_key}

    # Fund user account with 1000 USDT
    avail = await get_or_create_account(
        test_env.async_session,
        account_type=AccountType.USER_AVAILABLE,
        owner_type=OwnerType.USER,
        owner_id=user_id,
    )
    avail.balance_usdt = Decimal("1000.000000")
    await test_env.async_session.commit()

    # Amount too low: 50 RUB (< 100 RUB starter min)
    low_qr = "https://qr.nspk.ru/AD100000000000000000000000000001?sum=5000"
    low_resp = test_env.client.post(
        "/v1/user/orders/create",
        headers=headers,
        json={"qr_payload": low_qr, "amount_rub": "50.00"},
    )
    assert low_resp.status_code == 422
    assert low_resp.json()["error"]["code"] == "ORDER_AMOUNT_OUT_OF_LIMITS"

    # Maintenance mode test
    admin_headers = {"X-Admin-Key": test_env.settings.admin_api_key}
    test_env.client.post(
        "/v1/admin/maintenance", headers=admin_headers, json={"enabled": True}
    )

    valid_qr = "https://qr.nspk.ru/AD100000000000000000000000000002?sum=100000"
    maint_resp = test_env.client.post(
        "/v1/user/orders/create",
        headers={**headers, "Idempotency-Key": "k2"},
        json={"qr_payload": valid_qr, "amount_rub": "1000.00"},
    )
    assert maint_resp.status_code == 503
    assert maint_resp.json()["error"]["code"] == "MAINTENANCE_MODE"

    # Turn off maintenance mode
    test_env.client.post(
        "/v1/admin/maintenance", headers=admin_headers, json={"enabled": False}
    )

    # Create order successfully
    ok_resp = test_env.client.post(
        "/v1/user/orders/create",
        headers={**headers, "Idempotency-Key": "k3"},
        json={"qr_payload": valid_qr, "amount_rub": "1000.00"},
    )
    assert ok_resp.status_code == 201
    order_id = ok_resp.json()["order_id"]

    # Check trader pool: qr_payload must be masked ("")
    pool_resp = test_env.client.get("/v1/trader/orders/pool", headers=trader_headers)
    assert pool_resp.status_code == 200
    pool_orders = [o for o in pool_resp.json() if o["order_id"] == order_id]
    assert len(pool_orders) == 1
    assert pool_orders[0]["qr_payload"] == ""


@pytest.mark.anyio
async def test_user_dispute_resolution_verdicts(test_env: TestEnv) -> None:
    # Setup User and Trader
    reg = test_env.client.post(
        "/v1/auth/register",
        json={"telegram_id": 987654321, "telegram_username": "dispute_user"},
    )
    user_token = reg.json()["access_token"]
    user_id = UUID(reg.json()["user"]["id"])
    user_headers = {"Authorization": f"Bearer {user_token}"}

    trader = Trader(
        id=uuid4(),
        name="Dispute Trader",
        api_key="tk_dispute_trader",
        is_online=True,
    )
    test_env.sync_session.add(trader)
    test_env.sync_session.commit()
    trader_headers = {"X-Trader-Key": trader.api_key}

    # Fund user with 500 USDT, trader with 500 USDT
    u_avail = await get_or_create_account(
        test_env.async_session,
        account_type=AccountType.USER_AVAILABLE,
        owner_type=OwnerType.USER,
        owner_id=user_id,
    )
    u_avail.balance_usdt = Decimal("500.000000")

    t_avail = await get_or_create_account(
        test_env.async_session,
        account_type=AccountType.TRADER_AVAILABLE,
        owner_type=OwnerType.TRADER,
        owner_id=trader.id,
    )
    t_avail.balance_usdt = Decimal("500.000000")

    # Add bank account for trader
    bank = TraderBankAccount(
        trader_id=trader.id,
        bank_name="Sber",
        account_label="*1111",
        daily_limit_rub=Decimal("100000.00"),
        is_active=True,
    )
    test_env.sync_session.add(bank)
    test_env.sync_session.commit()

    # --- Scenario 1: Resolved_Failed ---
    qr_1 = "https://qr.nspk.ru/AD100000000000000000000000000010?sum=100000"
    o1_resp = test_env.client.post(
        "/v1/user/orders/create",
        headers={**user_headers, "Idempotency-Key": "disp-fail-1"},
        json={"qr_payload": qr_1, "amount_rub": "1000.00"},
    )
    assert o1_resp.status_code == 201
    o1_id = UUID(o1_resp.json()["order_id"])

    # Trader accepts
    acc1 = test_env.client.post(
        f"/v1/trader/orders/{o1_id}/accept", headers=trader_headers
    )
    assert acc1.status_code == 200

    # User opens dispute
    d1_resp = test_env.client.post(
        f"/v1/user/orders/{o1_id}/dispute",
        headers=user_headers,
        json={"reason": "Trader didn't pay"},
    )
    assert d1_resp.status_code == 200

    # Arbitrator resolves as Resolved_Failed
    resolved_fail = await resolve_dispute(
        test_env.async_session,
        order_id=o1_id,
        verdict=DisputeVerdict.RESOLVED_FAILED,
    )
    assert resolved_fail.status == OrderStatus.CANCELED.value
    assert_ledger_zero_sum(test_env.sync_session)

    # --- Scenario 2: Resolved_Paid ---
    qr_2 = "https://qr.nspk.ru/AD100000000000000000000000000020?sum=100000"
    o2_resp = test_env.client.post(
        "/v1/user/orders/create",
        headers={**user_headers, "Idempotency-Key": "disp-paid-1"},
        json={"qr_payload": qr_2, "amount_rub": "1000.00"},
    )
    assert o2_resp.status_code == 201
    o2_id = UUID(o2_resp.json()["order_id"])

    acc2 = test_env.client.post(
        f"/v1/trader/orders/{o2_id}/accept", headers=trader_headers
    )
    assert acc2.status_code == 200

    d2_resp = test_env.client.post(
        f"/v1/user/orders/{o2_id}/dispute",
        headers=user_headers,
        json={"reason": "Check authenticity dispute"},
    )
    assert d2_resp.status_code == 200

    resolved_paid = await resolve_dispute(
        test_env.async_session,
        order_id=o2_id,
        verdict=DisputeVerdict.RESOLVED_PAID,
    )
    assert resolved_paid.status == OrderStatus.PAID.value
    assert_ledger_zero_sum(test_env.sync_session)

    # --- Scenario 3: Resolved_Penalty ---
    qr_3 = "https://qr.nspk.ru/AD100000000000000000000000000030?sum=100000"
    o3_resp = test_env.client.post(
        "/v1/user/orders/create",
        headers={**user_headers, "Idempotency-Key": "disp-pen-1"},
        json={"qr_payload": qr_3, "amount_rub": "1000.00"},
    )
    assert o3_resp.status_code == 201
    o3_id = UUID(o3_resp.json()["order_id"])

    acc3 = test_env.client.post(
        f"/v1/trader/orders/{o3_id}/accept", headers=trader_headers
    )
    assert acc3.status_code == 200

    d3_resp = test_env.client.post(
        f"/v1/user/orders/{o3_id}/dispute",
        headers=user_headers,
        json={"reason": "Trader uploaded fake receipt"},
    )
    assert d3_resp.status_code == 200

    resolved_pen = await resolve_dispute(
        test_env.async_session,
        order_id=o3_id,
        verdict=DisputeVerdict.RESOLVED_PENALTY,
        penalty_usdt=Decimal("5.000000"),
    )
    assert resolved_pen.status == OrderStatus.CANCELED.value
    test_env.sync_session.refresh(trader)
    assert trader.is_banned is True
    assert trader.is_online is False
    assert_ledger_zero_sum(test_env.sync_session)

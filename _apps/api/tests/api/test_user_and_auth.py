"""Tests for User and Auth flows: Telegram WebApp login, JWT lifecycle, QR parsing, and Order lifecycle."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from conftest import TestEnv, assert_ledger_zero_sum
from p2p_api.db.models import (
    AccountType,
    DisputeVerdict,
    LedgerDirection,
    LedgerReferenceType,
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

    dup_resp = test_env.client.post(
        "/v1/auth/register",
        json={
            "telegram_id": 999111222,
            "telegram_username": "test_alice",
        },
    )
    assert dup_resp.status_code == 409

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

    refresh_resp = test_env.client.post(
        "/v1/auth/refresh",
        headers={"X-Refresh-Token": refresh_token},
    )
    assert refresh_resp.status_code == 200
    refreshed_data = refresh_resp.json()
    assert "access_token" in refreshed_data
    assert refreshed_data["user"]["id"] == data["user"]["id"]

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

    login_resp = test_env.client.post(
        "/v1/auth/login",
        json={"telegram_id": 888777666},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]
    auth_headers = {"Authorization": f"Bearer {token}"}

    code = compute_totp(secret)
    verify_resp = test_env.client.post(
        "/v1/auth/2fa/verify",
        headers=auth_headers,
        json={"totp_code": code},
    )
    assert verify_resp.status_code == 200
    assert verify_resp.json()["valid"] is True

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

    create_fail_resp = test_env.client.post(
        "/v1/user/orders/create",
        headers={**auth_headers, "Idempotency-Key": "order-user-test-1"},
        json={"qr_payload": qr_str, "amount_rub": "5000.00"},
    )
    assert create_fail_resp.status_code == 422
    assert create_fail_resp.json()["error"]["code"] == "INSUFFICIENT_FUNDS"

    avail_acc = await get_or_create_account(
        test_env.async_session,
        account_type=AccountType.USER_AVAILABLE,
        owner_type=OwnerType.USER,
        owner_id=uuid4() if isinstance(user_id, str) else user_id,
    )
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

    frozen_acc = await get_or_create_account(
        test_env.async_session,
        account_type=AccountType.USER_FROZEN,
        owner_type=OwnerType.USER,
        owner_id=u_uuid,
    )
    assert frozen_acc.balance_usdt > Decimal("0.000000")

    dup_qr_resp = test_env.client.post(
        "/v1/user/orders/create",
        headers={**auth_headers, "Idempotency-Key": "order-user-test-dup"},
        json={"qr_payload": qr_str, "amount_rub": "5000.00"},
    )
    assert dup_qr_resp.status_code == 409

    get_resp = test_env.client.get(
        f"/v1/user/orders/{order_id}",
        headers=auth_headers,
    )
    assert get_resp.status_code == 200
    assert get_resp.json()["order_id"] == order_id

    list_resp = test_env.client.get("/v1/user/orders", headers=auth_headers)
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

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
    reg = test_env.client.post(
        "/v1/auth/register",
        json={"telegram_id": 123456789, "telegram_username": "limits_user"},
    )
    user_token = reg.json()["access_token"]
    user_id = UUID(reg.json()["user"]["id"])
    headers = {"Authorization": f"Bearer {user_token}", "Idempotency-Key": "k1"}

    trader = Trader(
        id=uuid4(),
        name="Pool Trader",
        api_key="tk_pool_trader",
        is_online=True,
    )
    test_env.sync_session.add(trader)
    test_env.sync_session.commit()
    trader_headers = {"X-Trader-Key": trader.api_key}

    avail = await get_or_create_account(
        test_env.async_session,
        account_type=AccountType.USER_AVAILABLE,
        owner_type=OwnerType.USER,
        owner_id=user_id,
    )
    avail.balance_usdt = Decimal("1000.000000")
    await test_env.async_session.commit()

    low_qr = "https://qr.nspk.ru/AD100000000000000000000000000001?sum=5000"
    low_resp = test_env.client.post(
        "/v1/user/orders/create",
        headers=headers,
        json={"qr_payload": low_qr, "amount_rub": "50.00"},
    )
    assert low_resp.status_code == 422
    assert low_resp.json()["error"]["code"] == "ORDER_AMOUNT_OUT_OF_LIMITS"

    admin_headers = test_env.admin_headers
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

    test_env.client.post(
        "/v1/admin/maintenance", headers=admin_headers, json={"enabled": False}
    )

    ok_resp = test_env.client.post(
        "/v1/user/orders/create",
        headers={**headers, "Idempotency-Key": "k3"},
        json={"qr_payload": valid_qr, "amount_rub": "1000.00"},
    )
    assert ok_resp.status_code == 201
    order_id = ok_resp.json()["order_id"]

    pool_resp = test_env.client.get("/v1/trader/orders/pool", headers=trader_headers)
    assert pool_resp.status_code == 200
    pool_orders = [o for o in pool_resp.json() if o["order_id"] == order_id]
    assert len(pool_orders) == 1
    assert pool_orders[0]["qr_payload"] == ""


@pytest.mark.anyio
async def test_user_dispute_resolution_verdicts(test_env: TestEnv) -> None:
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

    bank = TraderBankAccount(
        trader_id=trader.id,
        bank_name="Sber",
        account_label="*1111",
        daily_limit_rub=Decimal("100000.00"),
        is_active=True,
    )
    test_env.sync_session.add(bank)
    test_env.sync_session.commit()

    qr_1 = "https://qr.nspk.ru/AD100000000000000000000000000010?sum=100000"
    o1_resp = test_env.client.post(
        "/v1/user/orders/create",
        headers={**user_headers, "Idempotency-Key": "disp-fail-1"},
        json={"qr_payload": qr_1, "amount_rub": "1000.00"},
    )
    assert o1_resp.status_code == 201
    o1_id = UUID(o1_resp.json()["order_id"])

    acc1 = test_env.client.post(
        f"/v1/trader/orders/{o1_id}/accept", headers=trader_headers
    )
    assert acc1.status_code == 200

    d1_resp = test_env.client.post(
        f"/v1/user/orders/{o1_id}/dispute",
        headers=user_headers,
        json={"reason": "Trader didn't pay"},
    )
    assert d1_resp.status_code == 200

    resolved_fail = await resolve_dispute(
        test_env.async_session,
        order_id=o1_id,
        verdict=DisputeVerdict.RESOLVED_FAILED,
    )
    assert resolved_fail.status == OrderStatus.CANCELED.value
    assert_ledger_zero_sum(test_env.sync_session)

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


@pytest.mark.anyio
async def test_v1_canonical_orders_flow(test_env: TestEnv) -> None:
    user_reg = test_env.client.post(
        "/v1/auth/register",
        json={"telegram_id": 999111888, "role": "user", "password": "UserPass123!"},
    )
    assert user_reg.status_code == 201
    user_token = user_reg.json()["access_token"]
    user_id = UUID(user_reg.json()["user"]["id"])
    user_headers = {"Authorization": f"Bearer {user_token}"}

    from p2p_api.services.ledger import LedgerLine, post_transaction

    user_acc = await get_or_create_account(
        test_env.async_session,
        account_type=AccountType.USER_AVAILABLE,
        owner_type=OwnerType.USER,
        owner_id=user_id,
    )
    ext_acc = await get_or_create_account(
        test_env.async_session,
        account_type=AccountType.EXTERNAL_SETTLEMENT,
        owner_type=OwnerType.EXTERNAL,
        owner_id=uuid4(),
    )
    await post_transaction(
        test_env.async_session,
        reference_id=uuid4(),
        reference_type=LedgerReferenceType.DEPOSIT,
        idempotency_key="fund-canon-user",
        lines=[
            LedgerLine(
                account_id=ext_acc.id,
                direction=LedgerDirection.DEBIT,
                amount_usdt=Decimal("100.000000"),
            ),
            LedgerLine(
                account_id=user_acc.id,
                direction=LedgerDirection.CREDIT,
                amount_usdt=Decimal("100.000000"),
            ),
        ],
    )
    await test_env.async_session.commit()

    quote_resp = test_env.client.post(
        "/v1/orders/quote",
        headers=user_headers,
        json={"amount_rub": "4500.00"},
    )
    assert quote_resp.status_code == 200
    assert quote_resp.json()["amount_rub"] == "4500.00"

    quote_cached_resp = test_env.client.post(
        "/v1/orders/quote",
        headers=user_headers,
        json={"amount_rub": "4500.00"},
    )
    assert quote_cached_resp.status_code == 200
    assert quote_cached_resp.json() == quote_resp.json()

    qr = "https://qr.nspk.ru/AD10000000000000000000000000CANON1?sum=450000"
    create_resp = test_env.client.post(
        "/v1/orders",
        headers={**user_headers, "Idempotency-Key": "canon-order-1"},
        json={"qr_payload": qr, "amount_rub": "4500.00"},
    )
    assert create_resp.status_code == 201
    order_data = create_resp.json()
    order_id = UUID(order_data["order_id"])
    assert order_data["status"] == OrderStatus.CREATED.value

    list_resp = test_env.client.get(
        "/v1/orders",
        headers=user_headers,
    )
    assert list_resp.status_code == 200
    ids = [o["order_id"] for o in list_resp.json()]
    assert str(order_id) in ids

    cancel_resp = test_env.client.post(
        f"/v1/orders/{order_id}/cancel",
        headers=user_headers,
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == OrderStatus.CANCELED.value
    assert_ledger_zero_sum(test_env.sync_session)


def test_telegram_oauth_login_and_callback(test_env: TestEnv) -> None:
    """Verify Telegram OAuth authentication via POST endpoint and GET callback."""
    import hashlib
    import hmac
    import time

    bot_token = test_env.settings.telegram_bot_token or "test_bot_token_123"
    test_env.settings.telegram_bot_token = bot_token

    auth_ts = int(time.time())
    tg_id = 777888999
    payload = {
        "id": tg_id,
        "first_name": "OAuthUser",
        "username": "oauth_user",
        "auth_date": auth_ts,
    }
    check_str = "\n".join(f"{k}={v}" for k, v in sorted(payload.items()))
    secret_key = hashlib.sha256(bot_token.encode("utf-8")).digest()
    sig = hmac.new(secret_key, check_str.encode("utf-8"), hashlib.sha256).hexdigest()

    # 1. POST /v1/auth/telegram/oauth
    post_resp = test_env.client.post(
        "/v1/auth/telegram/oauth",
        json={**payload, "hash": sig},
    )
    assert post_resp.status_code == 200
    data = post_resp.json()
    assert "access_token" in data
    assert data["user"]["telegram_id"] == tg_id
    assert data["user"]["telegram_username"] == "oauth_user"
    assert data["user"]["role"] == "user"

    # 2. GET /v1/auth/telegram/callback (OAuth redirect)
    cb_resp = test_env.client.get(
        f"/v1/auth/telegram/callback?id={tg_id}&auth_date={auth_ts}&hash={sig}&username=oauth_user&first_name=OAuthUser"
    )
    assert cb_resp.status_code == 200
    assert cb_resp.json()["user"]["telegram_id"] == tg_id

    # 3. Bad signature -> 401
    bad_resp = test_env.client.post(
        "/v1/auth/telegram/oauth",
        json={**payload, "hash": "invalid_hash_value"},
    )
    assert bad_resp.status_code == 401


@pytest.mark.anyio
async def test_admin_startup_credentials_generation_and_login(
    test_env: TestEnv,
) -> None:
    """Verify dynamic startup admin credentials generation, password login, and admin access."""
    from p2p_api.services.admin import generate_startup_admin_credentials

    creds = await generate_startup_admin_credentials(
        test_env.async_session,
        test_env.settings,
        admin_username="superadmin",
    )
    assert creds.username == "superadmin"
    assert len(creds.password) >= 16
    assert creds.token

    # Direct token works
    direct_headers = {"Authorization": f"Bearer {creds.token}"}
    maint_resp = test_env.client.get("/v1/admin/reports/pnl", headers=direct_headers)
    assert maint_resp.status_code == 200

    # Password login works via /v1/auth/login
    login_resp = test_env.client.post(
        "/v1/auth/login",
        json={"username": "superadmin", "password": creds.password},
    )
    assert login_resp.status_code == 200
    access_token = login_resp.json()["access_token"]
    assert login_resp.json()["user"]["role"] == "admin"

    bearer_headers = {"Authorization": f"Bearer {access_token}"}
    pnl_resp = test_env.client.get("/v1/admin/reports/pnl", headers=bearer_headers)
    assert pnl_resp.status_code == 200


def test_admin_auth_forbidden_for_regular_user(test_env: TestEnv) -> None:
    """Verify regular user token is rejected from admin endpoints with 403 Forbidden."""
    reg = test_env.client.post(
        "/v1/auth/register",
        json={"telegram_id": 999111222, "password": "UserPass123!"},
    )
    assert reg.status_code == 201
    user_token = reg.json()["access_token"]

    user_headers = {"Authorization": f"Bearer {user_token}"}
    resp = test_env.client.get("/v1/admin/reports/pnl", headers=user_headers)
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "FORBIDDEN"

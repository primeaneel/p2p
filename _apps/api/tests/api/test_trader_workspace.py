"""Tests for Trader Workspace: Bank Accounts, Shifts, Acceptance, Receipt Upload, and Cancellations."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from conftest import TestEnv, assert_ledger_zero_sum, make_valid_bank_pdf, sign_headers
from p2p_api.db.models import (
    Dispute,
    Merchant,
    Order,
    OrderStatus,
    OwnerType,
    Trader,
    User,
)
from p2p_domain.security import compute_totp
from sqlalchemy import select


def test_trader_bank_shift_and_telegram_setup(test_env: TestEnv) -> None:
    trader = Trader(
        id=uuid4(),
        name="Trader Shift Manager",
        api_key="tk_test_shift",
        spread_rate=Decimal("0.015000"),
    )
    test_env.sync_session.add(trader)
    test_env.sync_session.commit()

    admin_headers = {"X-Admin-Key": test_env.settings.admin_api_key}
    headers = {"X-Trader-Key": trader.api_key}

    # Fund trader so available balance >= 15 USDT
    test_env.client.post(
        f"/v1/admin/traders/{trader.id}/deposit",
        headers=admin_headers,
        json={
            "amount_usdt": "100.000000",
            "account_type": "trader_available",
            "idempotency_key": "dep-shift-1",
        },
    )

    # Add bank account
    bank_resp = test_env.client.post(
        "/v1/trader/banks",
        headers=headers,
        json={
            "bank_name": "Tinkoff",
            "account_label": "*4321",
            "daily_limit_rub": "100000.00",
        },
    )
    assert bank_resp.status_code == 201
    assert bank_resp.json()["bank_name"] == "Tinkoff"

    # Toggle shift online
    shift_resp = test_env.client.post(
        "/v1/trader/shift",
        headers=headers,
        json={
            "is_online": True,
            "min_order_rub": "1000.00",
            "max_order_rub": "15000.00",
        },
    )
    assert shift_resp.status_code == 200
    assert shift_resp.json()["is_online"] is True

    # Link Telegram chat ID
    tg_resp = test_env.client.post(
        "/v1/trader/telegram",
        headers=headers,
        json={"telegram_chat_id": "999888777"},
    )
    assert tg_resp.status_code == 200
    assert tg_resp.json()["telegram_chat_id"] == "999888777"

    # Check Trader Profile
    me_resp = test_env.client.get("/v1/trader/me", headers=headers)
    assert me_resp.status_code == 200
    assert me_resp.json()["telegram_chat_id"] == "999888777"


def test_trader_order_execution_and_settlement(test_env: TestEnv) -> None:
    merchant = Merchant(
        id=uuid4(),
        name="Merchant Store",
        api_key="pk_test_store",
        api_secret="sk_test_store_sec",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    trader = Trader(
        id=uuid4(),
        name="Trader Operator",
        api_key="tk_test_operator",
        spread_rate=Decimal("0.015000"),
        telegram_chat_id="tg_op_1",
    )
    test_env.sync_session.add_all([merchant, trader])
    test_env.sync_session.commit()

    admin_headers = {"X-Admin-Key": test_env.settings.admin_api_key}
    trader_headers = {"X-Trader-Key": trader.api_key}

    # Deposit available USDT to trader
    dep_resp = test_env.client.post(
        f"/v1/admin/traders/{trader.id}/deposit",
        headers=admin_headers,
        json={
            "amount_usdt": "200.000000",
            "account_type": "trader_available",
            "idempotency_key": "dep-op-1",
        },
    )
    assert dep_resp.status_code == 200

    # Configure trader bank and shift
    test_env.client.post(
        "/v1/trader/banks",
        headers=trader_headers,
        json={
            "bank_name": "Tinkoff",
            "account_label": "*5678",
            "daily_limit_rub": "50000.00",
        },
    )
    test_env.client.post(
        "/v1/trader/shift",
        headers=trader_headers,
        json={
            "is_online": True,
            "min_order_rub": "1000.00",
            "max_order_rub": "15000.00",
        },
    )

    # Merchant creates order
    body = json.dumps(
        {
            "merchant_order_id": "ord-exec-01",
            "amount_rub": "5000.00",
            "qr_payload": "https://qr.nspk.ru/AD1000EXEC01?sum=500000",
            "webhook_url": "https://merchant.example/webhook",
        }
    ).encode("utf-8")
    create_resp = test_env.client.post(
        "/v1/orders/create",
        content=body,
        headers=sign_headers(merchant.api_key, merchant.api_secret, body),
    )
    assert create_resp.status_code == 201
    order_id = create_resp.json()["order_id"]

    # Trader accepts order
    acc_resp = test_env.client.post(
        f"/v1/trader/orders/{order_id}/accept",
        headers=trader_headers,
    )
    assert acc_resp.status_code == 200
    assert acc_resp.json()["status"] == "processing"

    # Trader gets order details and QR deep link
    order_detail = test_env.client.get(
        f"/v1/trader/orders/{order_id}",
        headers=trader_headers,
    )
    assert order_detail.status_code == 200
    assert order_detail.json()["status"] == "processing"

    qr_resp = test_env.client.get(
        f"/v1/trader/orders/{order_id}/qr",
        headers=trader_headers,
    )
    assert qr_resp.status_code == 200
    assert qr_resp.json()["deep_link"] == "https://qr.nspk.ru/AD1000EXEC01?sum=500000"

    # Move to awaiting_receipt
    await_resp = test_env.client.post(
        f"/v1/trader/orders/{order_id}/awaiting-receipt",
        headers=trader_headers,
    )
    assert await_resp.status_code == 200
    assert await_resp.json()["status"] == "awaiting_receipt"

    # Upload valid bank receipt
    pdf_bytes = make_valid_bank_pdf(
        amount_str="5000.00",
        paid_at=datetime.now(UTC) + timedelta(minutes=1),
    )
    receipt_resp = test_env.client.post(
        f"/v1/trader/orders/{order_id}/receipt",
        headers=trader_headers,
        files={"file": ("receipt.pdf", pdf_bytes, "application/pdf")},
    )
    assert receipt_resp.status_code == 200
    assert receipt_resp.json()["order_status"] == "paid"
    assert receipt_resp.json()["verification_status"] == "verified"

    # Verify webhook cycle and notifications
    statuses = [w["status"] for w in test_env.webhooks_sent]
    assert "created" in statuses
    assert "processing" in statuses
    assert "awaiting_receipt" in statuses
    assert "paid" in statuses

    assert_ledger_zero_sum(test_env.sync_session)


def test_trader_cancel_reroute_and_hourly_limit(test_env: TestEnv) -> None:
    merchant = Merchant(
        id=uuid4(),
        name="Shop Cancel Test",
        api_key="pk_test_cancel",
        api_secret="sk_test_cancel_sec",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    trader = Trader(
        id=uuid4(),
        name="Trader Volatile",
        api_key="tk_test_volatile",
        spread_rate=Decimal("0.015000"),
        is_online=True,
    )
    test_env.sync_session.add_all([merchant, trader])
    test_env.sync_session.commit()

    admin_headers = {"X-Admin-Key": test_env.settings.admin_api_key}
    trader_headers = {"X-Trader-Key": trader.api_key}

    test_env.client.post(
        f"/v1/admin/traders/{trader.id}/deposit",
        headers=admin_headers,
        json={
            "amount_usdt": "500.000000",
            "account_type": "trader_available",
            "idempotency_key": "dep-cancel-1",
        },
    )
    test_env.client.post(
        "/v1/trader/banks",
        headers=trader_headers,
        json={
            "bank_name": "Sber",
            "account_label": "*0000",
            "daily_limit_rub": "100000.00",
        },
    )

    # Trader cancels first 3 orders successfully (re-routed back to 'created')
    for i in range(4):
        body = json.dumps(
            {
                "merchant_order_id": f"m-cancel-suite-{i}",
                "amount_rub": "2000.00",
                "qr_payload": f"https://qr.nspk.ru/AD1000CSUITE{i}?sum=200000",
                "webhook_url": "https://merchant.example/webhook",
            }
        ).encode("utf-8")
        ord_id = test_env.client.post(
            "/v1/orders/create",
            content=body,
            headers=sign_headers(merchant.api_key, merchant.api_secret, body),
        ).json()["order_id"]

        acc = test_env.client.post(
            f"/v1/trader/orders/{ord_id}/accept",
            headers=trader_headers,
        )
        assert acc.status_code == 200

        cancel = test_env.client.post(
            f"/v1/trader/orders/{ord_id}/cancel",
            headers=trader_headers,
        )
        if i < 3:
            assert cancel.status_code == 200
            assert cancel.json()["status"] == "created"
        else:
            # 4th cancellation within 1 hour exceeds limit
            assert cancel.status_code == 429
            assert cancel.json()["error"]["code"] == "TOO_MANY_CANCELLATIONS"

    assert_ledger_zero_sum(test_env.sync_session)


def test_trader_shift_requires_active_bank_and_min_balance(
    test_env: TestEnv,
) -> None:
    trader = Trader(
        id=uuid4(),
        name="Shift Guard Trader",
        api_key="tk_shift_guard",
        spread_rate=Decimal("0.015000"),
    )
    test_env.sync_session.add(trader)
    test_env.sync_session.commit()

    headers = {"X-Trader-Key": trader.api_key}
    admin_headers = {"X-Admin-Key": test_env.settings.admin_api_key}

    # 1. Attempt to go online with 0 balance -> rejected (INSUFFICIENT_BALANCE)
    fail_bal = test_env.client.post(
        "/v1/trader/shift",
        headers=headers,
        json={"is_online": True},
    )
    assert fail_bal.status_code == 409
    assert fail_bal.json()["error"]["code"] == "INSUFFICIENT_BALANCE"

    # 2. Fund trader balance >= 15 USDT
    test_env.client.post(
        f"/v1/admin/traders/{trader.id}/deposit",
        headers=admin_headers,
        json={
            "amount_usdt": "25.000000",
            "account_type": "trader_available",
            "idempotency_key": "dep-shift-guard-1",
        },
    )

    # 3. Attempt to go online without active bank account -> rejected (INVALID_ORDER_STATE)
    fail_bank = test_env.client.post(
        "/v1/trader/shift",
        headers=headers,
        json={"is_online": True},
    )
    assert fail_bank.status_code == 409
    assert fail_bank.json()["error"]["code"] == "INVALID_ORDER_STATE"

    # 4. Add active bank account
    bank_resp = test_env.client.post(
        "/v1/trader/banks",
        headers=headers,
        json={
            "bank_name": "Alfa",
            "account_label": "*9876",
            "daily_limit_rub": "50000.00",
        },
    )
    assert bank_resp.status_code == 201

    # 5. Now going online succeeds
    ok_shift = test_env.client.post(
        "/v1/trader/shift",
        headers=headers,
        json={"is_online": True},
    )
    assert ok_shift.status_code == 200
    assert ok_shift.json()["is_online"] is True

    # 6. Going offline succeeds
    off_shift = test_env.client.post(
        "/v1/trader/shift",
        headers=headers,
        json={"is_online": False},
    )
    assert off_shift.status_code == 200
    assert off_shift.json()["is_online"] is False


def test_bank_limits_enforcement_and_dispute_failed_reversal(
    test_env: TestEnv,
) -> None:
    merchant = Merchant(
        id=uuid4(),
        name="Bank Limit Store",
        api_key="pk_bank_limit_store",
        api_secret="sk_bank_limit_sec",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    trader = Trader(
        id=uuid4(),
        name="Bank Limit Trader",
        api_key="tk_bank_limit_trader",
        spread_rate=Decimal("0.015000"),
    )
    test_env.sync_session.add_all([merchant, trader])
    test_env.sync_session.commit()

    admin_headers = {"X-Admin-Key": test_env.settings.admin_api_key}
    trader_headers = {"X-Trader-Key": trader.api_key}

    # Fund trader balance
    test_env.client.post(
        f"/v1/admin/traders/{trader.id}/deposit",
        headers=admin_headers,
        json={
            "amount_usdt": "200.000000",
            "account_type": "trader_available",
            "idempotency_key": "dep-bank-limit-1",
        },
    )

    # Configure bank profile with daily limit 5000.00 RUB
    test_env.client.post(
        "/v1/trader/banks",
        headers=trader_headers,
        json={
            "bank_name": "T-Bank",
            "account_label": "*1122",
            "daily_limit_rub": "5000.00",
        },
    )
    test_env.client.post(
        "/v1/trader/shift",
        headers=trader_headers,
        json={"is_online": True},
    )

    # 1. Merchant creates order exceeding daily limit: 6000.00 RUB
    body_exceed = json.dumps(
        {
            "merchant_order_id": "m-exceed-limit-1",
            "amount_rub": "6000.00",
            "qr_payload": "https://qr.nspk.ru/AD1000EXCEED01?sum=600000",
            "webhook_url": "https://merchant.example/wh",
        }
    ).encode("utf-8")
    resp_exceed = test_env.client.post(
        "/v1/orders/create",
        content=body_exceed,
        headers=sign_headers(merchant.api_key, merchant.api_secret, body_exceed),
    )
    assert resp_exceed.status_code == 201
    exceed_id = resp_exceed.json()["order_id"]

    # Trader acceptance fails with BANK_LIMIT_EXCEEDED
    fail_acc = test_env.client.post(
        f"/v1/trader/orders/{exceed_id}/accept",
        headers=trader_headers,
    )
    assert fail_acc.status_code == 409
    assert fail_acc.json()["error"]["code"] == "BANK_LIMIT_EXCEEDED"

    # 2. Merchant creates order fitting limit: 3000.00 RUB
    body_ok = json.dumps(
        {
            "merchant_order_id": "m-ok-limit-1",
            "amount_rub": "3000.00",
            "qr_payload": "https://qr.nspk.ru/AD1000OKLIMIT01?sum=300000",
            "webhook_url": "https://merchant.example/wh",
        }
    ).encode("utf-8")
    resp_ok = test_env.client.post(
        "/v1/orders/create",
        content=body_ok,
        headers=sign_headers(merchant.api_key, merchant.api_secret, body_ok),
    )
    assert resp_ok.status_code == 201
    ok_id = resp_ok.json()["order_id"]

    acc_ok = test_env.client.post(
        f"/v1/trader/orders/{ok_id}/accept",
        headers=trader_headers,
    )
    assert acc_ok.status_code == 200

    # Verify active bank daily_used_rub is now 3000.00
    banks_resp = test_env.client.get("/v1/trader/banks", headers=trader_headers)
    assert banks_resp.status_code == 200
    assert banks_resp.json()[0]["daily_used_rub"] == "3000.00"

    # Escalate order to dispute state (e.g. following on_hold timeout)
    order_row = test_env.sync_session.execute(
        select(Order).where(Order.id == UUID(ok_id))
    ).scalar_one()
    order_row.status = OrderStatus.DISPUTE.value
    test_env.sync_session.add(
        Dispute(
            order_id=order_row.id,
            opened_by=OwnerType.SYSTEM.value,
            reason="on_hold timeout",
        )
    )
    test_env.sync_session.commit()

    # Arbiter resolves dispute as Resolved_Failed (payment did not happen)
    res_resp = test_env.client.post(
        f"/v1/admin/disputes/{ok_id}/resolve",
        headers=admin_headers,
        json={"verdict": "Resolved_Failed"},
    )
    assert res_resp.status_code == 200
    assert res_resp.json()["status"] == "canceled"

    # Verify daily_used_rub has been restored back to 0.00
    banks_after = test_env.client.get("/v1/trader/banks", headers=trader_headers)
    assert banks_after.status_code == 200
    assert banks_after.json()[0]["daily_used_rub"] == "0.00"

    assert_ledger_zero_sum(test_env.sync_session)


def test_trader_order_details_and_deeplink(test_env: TestEnv) -> None:
    merchant = Merchant(
        id=uuid4(),
        name="DeepLink Merchant",
        api_key="pk_dl_merchant",
        api_secret="sk_dl_sec",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    trader = Trader(
        id=uuid4(),
        name="DeepLink Trader",
        api_key="tk_dl_trader",
        spread_rate=Decimal("0.015000"),
    )
    other_trader = Trader(
        id=uuid4(),
        name="Other Trader",
        api_key="tk_other_trader",
        spread_rate=Decimal("0.015000"),
    )
    test_env.sync_session.add_all([merchant, trader, other_trader])
    test_env.sync_session.commit()

    admin_headers = {"X-Admin-Key": test_env.settings.admin_api_key}
    trader_headers = {"X-Trader-Key": trader.api_key}
    other_headers = {"X-Trader-Key": other_trader.api_key}

    test_env.client.post(
        f"/v1/admin/traders/{trader.id}/deposit",
        headers=admin_headers,
        json={
            "amount_usdt": "100.000000",
            "account_type": "trader_available",
            "idempotency_key": "dep-dl-1",
        },
    )
    test_env.client.post(
        "/v1/trader/banks",
        headers=trader_headers,
        json={
            "bank_name": "Sber",
            "account_label": "*3344",
            "daily_limit_rub": "50000.00",
        },
    )
    test_env.client.post(
        "/v1/trader/shift",
        headers=trader_headers,
        json={"is_online": True},
    )

    qr_str = "https://qr.nspk.ru/AD1000DEEPLINK01?sum=250000"
    body = json.dumps(
        {
            "merchant_order_id": "m-dl-order-1",
            "amount_rub": "2500.00",
            "qr_payload": qr_str,
            "webhook_url": "https://merchant.example/wh",
        }
    ).encode("utf-8")
    c_resp = test_env.client.post(
        "/v1/orders/create",
        content=body,
        headers=sign_headers(merchant.api_key, merchant.api_secret, body),
    )
    assert c_resp.status_code == 201
    order_id = c_resp.json()["order_id"]

    test_env.client.post(
        f"/v1/trader/orders/{order_id}/accept",
        headers=trader_headers,
    )

    # 1. Assigned trader gets QR and deep link
    qr_resp = test_env.client.get(
        f"/v1/trader/orders/{order_id}/qr",
        headers=trader_headers,
    )
    assert qr_resp.status_code == 200
    qr_data = qr_resp.json()
    assert qr_data["order_id"] == order_id
    assert qr_data["qr_payload"] == qr_str
    assert qr_data["deep_link"] == qr_str
    assert qr_data["amount_rub"] == "2500.00"

    # 2. Assigned trader gets order details
    det_resp = test_env.client.get(
        f"/v1/trader/orders/{order_id}",
        headers=trader_headers,
    )
    assert det_resp.status_code == 200
    assert det_resp.json()["order_id"] == order_id
    assert det_resp.json()["amount_rub"] == "2500.00"

    # 3. Other trader cannot access this order
    unauth_resp = test_env.client.get(
        f"/v1/trader/orders/{order_id}/qr",
        headers=other_headers,
    )
    assert unauth_resp.status_code == 404


def test_trader_withdrawal_api_flow(test_env: TestEnv) -> None:
    trader = Trader(
        id=uuid4(),
        name="Trader Withdrawal API Target",
        api_key="tk_with_api",
        is_online=True,
    )
    test_env.sync_session.add(trader)
    test_env.sync_session.commit()

    admin_headers = {"X-Admin-Key": test_env.settings.admin_api_key}
    trader_headers = {"X-Trader-Key": trader.api_key}

    # Fund trader available balance (300 USDT)
    dep_resp = test_env.client.post(
        f"/v1/admin/traders/{trader.id}/deposit",
        headers=admin_headers,
        json={
            "amount_usdt": "300.000000",
            "account_type": "trader_available",
            "idempotency_key": "dep-w-trader-api",
        },
    )
    assert dep_resp.status_code == 200

    # 1. Setup 2FA
    setup_resp = test_env.client.post(
        "/v1/trader/security/2fa/setup",
        headers=trader_headers,
    )
    assert setup_resp.status_code == 200
    secret = setup_resp.json()["secret"]

    # 2. Add whitelist address with invalid TOTP -> 403
    bad_wl_resp = test_env.client.post(
        "/v1/trader/security/whitelist",
        headers=trader_headers,
        json={
            "address": "TRC20_TARGET_WALLET_ADDR_123",
            "totp_code": "000000",
        },
    )
    assert bad_wl_resp.status_code == 403
    assert bad_wl_resp.json()["error"]["code"] == "TWO_FACTOR_INVALID"

    # 3. Add whitelist address with valid TOTP -> 200 OK
    t0 = datetime.now(UTC)
    valid_code = compute_totp(secret, timestamp=t0.timestamp())
    wl_resp = test_env.client.post(
        "/v1/trader/security/whitelist",
        headers=trader_headers,
        json={
            "address": "TRC20_TARGET_WALLET_ADDR_123",
            "totp_code": valid_code,
        },
    )
    assert wl_resp.status_code == 200
    assert wl_resp.json()["whitelist_address"] == "TRC20_TARGET_WALLET_ADDR_123"

    # 4. Immediate withdrawal before 24h whitelist delay -> 403 WHITELIST_LOCKED
    with_locked_resp = test_env.client.post(
        "/v1/trader/withdrawals",
        headers=trader_headers,
        json={
            "target_address": "TRC20_TARGET_WALLET_ADDR_123",
            "amount_usdt": "60.000000",
            "totp_code": valid_code,
        },
    )
    assert with_locked_resp.status_code == 403
    assert with_locked_resp.json()["error"]["code"] == "WHITELIST_LOCKED"

    # 5. Fast-forward whitelist unlock in DB to simulate 24h elapsed
    test_env.sync_session.refresh(trader)
    trader.whitelist_unlock_at = datetime.now(UTC) - timedelta(hours=1)
    test_env.sync_session.commit()

    # 6. Below minimum amount (< 50 USDT) -> 422 WITHDRAWAL_POLICY_VIOLATION
    code_now = compute_totp(secret, timestamp=datetime.now(UTC).timestamp())
    with_min_resp = test_env.client.post(
        "/v1/trader/withdrawals",
        headers=trader_headers,
        json={
            "target_address": "TRC20_TARGET_WALLET_ADDR_123",
            "amount_usdt": "20.000000",
            "totp_code": code_now,
        },
    )
    assert with_min_resp.status_code == 422
    assert with_min_resp.json()["error"]["code"] == "WITHDRAWAL_POLICY_VIOLATION"

    # 7. Valid withdrawal (100 USDT) -> 201 Created
    with_ok_resp = test_env.client.post(
        "/v1/trader/withdrawals",
        headers=trader_headers,
        json={
            "target_address": "TRC20_TARGET_WALLET_ADDR_123",
            "amount_usdt": "100.000000",
            "totp_code": code_now,
        },
    )
    assert with_ok_resp.status_code == 201
    w_data = with_ok_resp.json()
    assert w_data["amount_usdt"] == "100.000000"
    assert w_data["network_fee_usdt"] == "1.500000"
    assert w_data["status"] == "pending"

    # 8. Second withdrawal within 24 hours (cooldown) -> 422 WITHDRAWAL_POLICY_VIOLATION
    with_cooldown_resp = test_env.client.post(
        "/v1/trader/withdrawals",
        headers=trader_headers,
        json={
            "target_address": "TRC20_TARGET_WALLET_ADDR_123",
            "amount_usdt": "60.000000",
            "totp_code": code_now,
        },
    )
    assert with_cooldown_resp.status_code == 422
    assert with_cooldown_resp.json()["error"]["code"] == "WITHDRAWAL_POLICY_VIOLATION"

    # 9. List trader withdrawals -> 200 OK
    list_resp = test_env.client.get(
        "/v1/trader/withdrawals",
        headers=trader_headers,
    )
    assert list_resp.status_code == 200
    rows = list_resp.json()
    assert len(rows) == 1
    assert rows[0]["withdrawal_id"] == w_data["withdrawal_id"]

    assert_ledger_zero_sum(test_env.sync_session)


def test_trader_dispute_on_expired_order(test_env: TestEnv) -> None:
    trader = Trader(
        id=uuid4(),
        name="Trader Appeal",
        api_key="tk_appeal_1",
        is_online=True,
    )
    test_env.sync_session.add(trader)
    test_env.sync_session.commit()

    admin_headers = {"X-Admin-Key": test_env.settings.admin_api_key}
    trader_headers = {"X-Trader-Key": trader.api_key}

    test_env.client.post(
        f"/v1/admin/traders/{trader.id}/deposit",
        headers=admin_headers,
        json={
            "amount_usdt": "200.000000",
            "account_type": "trader_available",
            "idempotency_key": "dep-appeal-1",
        },
    )

    # Create user order directly
    user_row = User(
        id=uuid4(),
        telegram_id=777123456,
        telegram_username="order_appeal_user",
        role="user",
    )
    order = Order(
        id=uuid4(),
        user_id=user_row.id,
        trader_id=trader.id,
        status=OrderStatus.EXPIRED.value,
        amount_rub=Decimal("3000.00"),
        amount_usdt=Decimal("30.000000"),
        platform_fee_usdt=Decimal("0.450000"),
        trader_spread_usdt=Decimal("0.300000"),
        rate_locked=Decimal("100.000000"),
        qr_payload="https://qr.nspk.ru/AD1000APPEAL1?sum=300000",
        qr_hash="hash_appeal_1",
        expires_at=datetime.now(UTC),
    )
    test_env.sync_session.add_all([user_row, order])
    test_env.sync_session.commit()

    # Trader opens dispute on expired order with PDF attachment
    pdf_bytes = b"%PDF-1.4 Fake bank statement..."
    appeal_resp = test_env.client.post(
        f"/v1/trader/orders/{order.id}/dispute",
        headers=trader_headers,
        data={
            "reason": "Late SBP payment confirmed by bank receipt",
            "comment": "Check attached",
        },
        files={"file": ("bank_receipt.pdf", pdf_bytes, "application/pdf")},
    )
    assert appeal_resp.status_code == 201
    appeal_data = appeal_resp.json()
    assert appeal_data["status"] == "dispute"
    assert appeal_data["reason"] == "Late SBP payment confirmed by bank receipt"
    assert appeal_data["order_id"] == str(order.id)
    assert appeal_data["evidence_url"] is not None

    test_env.sync_session.refresh(order)
    assert order.status == OrderStatus.DISPUTE.value
    assert_ledger_zero_sum(test_env.sync_session)

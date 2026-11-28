"""Tests for Trader Workspace: Bank Accounts, Shifts, Acceptance, Receipt Upload, and Cancellations."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from conftest import TestEnv, assert_ledger_zero_sum, make_valid_bank_pdf, sign_headers
from p2p_api.db.models import Merchant, Trader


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

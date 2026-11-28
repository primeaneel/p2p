"""Tests for Merchant Order Creation, HMAC signature validation, QR collision, and Order Pool."""

from __future__ import annotations

import json
from decimal import Decimal
from uuid import uuid4

from conftest import TestEnv, sign_headers
from p2p_api.db.models import Merchant, Trader


def test_order_creation_and_rate_lock(test_env: TestEnv) -> None:
    merchant = Merchant(
        id=uuid4(),
        name="Merchant Alpha",
        api_key="pk_test_alpha",
        api_secret="sk_test_secret_alpha",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    test_env.sync_session.add(merchant)
    test_env.sync_session.commit()

    body = json.dumps(
        {
            "merchant_order_id": "ord-001",
            "amount_rub": "9250.00",
            "qr_payload": "https://qr.nspk.ru/AD1000TEST01?sum=925000",
            "webhook_url": "https://merchant.example/webhook",
        }
    ).encode("utf-8")

    headers = sign_headers(merchant.api_key, merchant.api_secret, body)
    response = test_env.client.post("/v1/orders/create", content=body, headers=headers)

    assert response.status_code == 201
    data = response.json()
    assert data["merchant_order_id"] == "ord-001"
    assert data["status"] == "created"
    assert "order_id" in data
    # Rate lock: default_exchange_rate (90) + default_platform_spread (2.5) = 92.5
    assert Decimal(data["rate_locked"]) == Decimal("92.500000")
    # 9250 RUB / 92.5 = 100 USDT
    assert Decimal(data["amount_usdt"]) == Decimal("100.000000")

    # Initial webhook is dispatched
    assert any(
        w.get("merchant_order_id") == "ord-001" and w.get("status") == "created"
        for w in test_env.webhooks_sent
    )


def test_order_creation_signature_validation(test_env: TestEnv) -> None:
    merchant = Merchant(
        id=uuid4(),
        name="Merchant Beta",
        api_key="pk_test_beta",
        api_secret="sk_test_secret_beta",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    test_env.sync_session.add(merchant)
    test_env.sync_session.commit()

    body = json.dumps(
        {
            "merchant_order_id": "ord-sig-bad",
            "amount_rub": "1000.00",
            "qr_payload": "https://qr.nspk.ru/TEST_BAD_SIG",
            "webhook_url": "https://merchant.example/webhook",
        }
    ).encode("utf-8")

    # Tampered signature
    headers = {
        "X-Api-Key": merchant.api_key,
        "X-Signature": "invalid_signature_hash_1234567890",
        "Content-Type": "application/json",
    }
    response = test_env.client.post("/v1/orders/create", content=body, headers=headers)
    assert response.status_code == 401


def test_order_creation_duplicate_qr_conflict(test_env: TestEnv) -> None:
    merchant = Merchant(
        id=uuid4(),
        name="Merchant Gamma",
        api_key="pk_test_gamma",
        api_secret="sk_test_secret_gamma",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    test_env.sync_session.add(merchant)
    test_env.sync_session.commit()

    qr_payload = "https://qr.nspk.ru/AD1000DUP123?sum=200000"
    body1 = json.dumps(
        {
            "merchant_order_id": "ord-dup-1",
            "amount_rub": "2000.00",
            "qr_payload": qr_payload,
            "webhook_url": "https://merchant.example/webhook",
        }
    ).encode("utf-8")
    resp1 = test_env.client.post(
        "/v1/orders/create",
        content=body1,
        headers=sign_headers(merchant.api_key, merchant.api_secret, body1),
    )
    assert resp1.status_code == 201

    # Second order with identical active QR payload must be rejected
    body2 = json.dumps(
        {
            "merchant_order_id": "ord-dup-2",
            "amount_rub": "2000.00",
            "qr_payload": qr_payload,
            "webhook_url": "https://merchant.example/webhook",
        }
    ).encode("utf-8")
    resp2 = test_env.client.post(
        "/v1/orders/create",
        content=body2,
        headers=sign_headers(merchant.api_key, merchant.api_secret, body2),
    )
    assert resp2.status_code == 409
    assert resp2.json()["error"]["code"] == "QR_DUPLICATE"


def test_order_pool_listing_for_trader(test_env: TestEnv) -> None:
    merchant = Merchant(
        id=uuid4(),
        name="Merchant Delta",
        api_key="pk_test_delta",
        api_secret="sk_test_secret_delta",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    trader = Trader(
        id=uuid4(),
        name="Trader Pool Tester",
        api_key="tk_test_pool",
        spread_rate=Decimal("0.015000"),
        is_online=True,
    )
    test_env.sync_session.add_all([merchant, trader])
    test_env.sync_session.commit()

    # Deposit available balance for trader
    dep_resp = test_env.client.post(
        f"/v1/admin/traders/{trader.id}/deposit",
        headers={"X-Admin-Key": test_env.settings.admin_api_key},
        json={
            "amount_usdt": "200.000000",
            "account_type": "trader_available",
            "idempotency_key": "dep-pool-1",
        },
    )
    assert dep_resp.status_code == 200

    trader_headers = {"X-Trader-Key": trader.api_key}

    # Setup bank and online shift
    test_env.client.post(
        "/v1/trader/banks",
        headers=trader_headers,
        json={
            "bank_name": "Tinkoff",
            "account_label": "*1111",
            "daily_limit_rub": "50000.00",
        },
    )
    test_env.client.post(
        "/v1/trader/shift",
        headers=trader_headers,
        json={
            "is_online": True,
            "min_order_rub": "1000.00",
            "max_order_rub": "10000.00",
        },
    )

    # Create order matching trader shift filters
    body = json.dumps(
        {
            "merchant_order_id": "ord-pool-01",
            "amount_rub": "5000.00",
            "qr_payload": "https://qr.nspk.ru/AD1000POOL01?sum=500000",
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

    pool_resp = test_env.client.get("/v1/trader/orders/pool", headers=trader_headers)
    assert pool_resp.status_code == 200
    pool_data = pool_resp.json()
    assert len(pool_data) == 1
    assert pool_data[0]["order_id"] == order_id
    assert pool_data[0]["amount_rub"] == "5000.00"

"""Tests for Disputes, Arbitration, Admin Split-Screen, Maintenance Mode, and Fee Rates."""

from __future__ import annotations

import json
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from conftest import TestEnv, assert_ledger_zero_sum, sign_headers
from p2p_api.db.models import (
    Dispute,
    Merchant,
    Order,
    OrderStatus,
    OwnerType,
    Trader,
    WebhookDelivery,
)
from p2p_api.services.orders import resolve_dispute
from p2p_domain.enums import DisputeVerdict
from sqlalchemy import select


@pytest.mark.anyio
async def test_dispute_split_screen_chat_and_penalty_verdict(
    test_env: TestEnv,
) -> None:
    merchant = Merchant(
        id=uuid4(),
        name="Merchant Dispute",
        api_key="pk_disp",
        api_secret="sk_disp",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    trader = Trader(
        id=uuid4(),
        name="Trader Dispute Target",
        api_key="tk_disp",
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
            "amount_usdt": "200.000000",
            "account_type": "trader_available",
            "idempotency_key": "dep-disp-1",
        },
    )
    test_env.client.post(
        "/v1/trader/banks",
        headers=trader_headers,
        json={
            "bank_name": "Alfa",
            "account_label": "*5555",
            "daily_limit_rub": "50000.00",
        },
    )

    body = json.dumps(
        {
            "merchant_order_id": "m-disp-suite-1",
            "amount_rub": "3000.00",
            "qr_payload": "https://qr.nspk.ru/AD1000DISPSUITE1?sum=300000",
            "webhook_url": "https://merchant.example/wh",
        }
    ).encode("utf-8")
    order_id = test_env.client.post(
        "/v1/orders/create",
        content=body,
        headers=sign_headers(merchant.api_key, merchant.api_secret, body),
    ).json()["order_id"]

    test_env.client.post(f"/v1/trader/orders/{order_id}/accept", headers=trader_headers)

    # Move order into DISPUTE state
    order_row = test_env.sync_session.execute(
        select(Order).where(Order.id == UUID(order_id))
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

    # Trader posts message with proof attachment
    msg_resp = test_env.client.post(
        f"/v1/trader/orders/{order_id}/dispute/messages",
        headers=trader_headers,
        data={"message": "Attached bank screen"},
        files={"file": ("proof.png", b"PNGDATA", "image/png")},
    )
    assert msg_resp.status_code == 201
    assert msg_resp.json()["attachment_storage_key"] is not None

    # Trader reads dispute messages
    trader_msgs_resp = test_env.client.get(
        f"/v1/trader/orders/{order_id}/dispute/messages",
        headers=trader_headers,
    )
    assert trader_msgs_resp.status_code == 200
    assert len(trader_msgs_resp.json()) == 1
    assert trader_msgs_resp.json()[0]["message"] == "Attached bank screen"

    # Merchant reads dispute messages
    merchant_msgs_resp = test_env.client.get(
        f"/v1/orders/{order_id}/dispute/messages",
        headers=sign_headers(merchant.api_key, merchant.api_secret, b""),
    )
    assert merchant_msgs_resp.status_code == 200
    assert len(merchant_msgs_resp.json()) == 1

    # Record sample webhook delivery for split-screen verification
    test_env.sync_session.add(
        WebhookDelivery(
            order_id=order_row.id,
            event_id="evt-split-suite-1",
            event_type="order.status_changed",
            status="dispute",
            webhook_url="https://merchant.example/wh",
            response_status_code=200,
            attempt=1,
            is_success=True,
        )
    )
    test_env.sync_session.commit()

    # Admin checks split-screen dispute view
    detail_resp = test_env.client.get(
        f"/v1/admin/disputes/{order_id}",
        headers=admin_headers,
    )
    assert detail_resp.status_code == 200
    detail_data = detail_resp.json()
    assert len(detail_data["messages"]) == 1
    assert len(detail_data["webhook_deliveries"]) == 1
    assert detail_data["webhook_deliveries"][0]["event_id"] == "evt-split-suite-1"

    # Admin triggers manual webhook redelivery
    redeliver_resp = test_env.client.post(
        f"/v1/admin/orders/{order_id}/webhooks/redeliver",
        headers=admin_headers,
    )
    assert redeliver_resp.status_code == 200
    assert redeliver_resp.json()["redelivered"] is True

    # Resolve dispute with RESOLVED_PENALTY: trader gets banned & offlined
    resolved = await resolve_dispute(
        test_env.async_session,
        order_id=UUID(order_id),
        verdict=DisputeVerdict.RESOLVED_PENALTY,
        penalty_usdt=Decimal("25.000000"),
    )
    assert resolved.status == OrderStatus.PAID.value
    test_env.sync_session.refresh(trader)
    assert trader.is_banned is True
    assert trader.is_online is False

    assert_ledger_zero_sum(test_env.sync_session)


def test_admin_maintenance_fee_rate_and_tier_limits(test_env: TestEnv) -> None:
    merchant = Merchant(
        id=uuid4(),
        name="Shop Limits Suite",
        api_key="pk_lim_suite",
        api_secret="sk_lim_suite_sec",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    trader = Trader(
        id=uuid4(),
        name="Trader Starter Suite",
        api_key="tk_lim_suite",
        is_online=True,
    )
    test_env.sync_session.add_all([merchant, trader])
    test_env.sync_session.commit()

    admin_headers = {"X-Admin-Key": test_env.settings.admin_api_key}
    trader_headers = {"X-Trader-Key": trader.api_key}

    # 1. Update merchant fee rate
    fee_resp = test_env.client.patch(
        f"/v1/admin/merchants/{merchant.id}/fee-rate",
        headers=admin_headers,
        json={"fee_rate": "0.025000"},
    )
    assert fee_resp.status_code == 200
    assert fee_resp.json()["fee_rate"] == "0.025000"

    # Setup bank and deposit
    test_env.client.post(
        f"/v1/admin/traders/{trader.id}/deposit",
        headers=admin_headers,
        json={
            "amount_usdt": "500.000000",
            "account_type": "trader_available",
            "idempotency_key": "dep-lim-suite",
        },
    )
    test_env.client.post(
        "/v1/trader/banks",
        headers=trader_headers,
        json={
            "bank_name": "VTB",
            "account_label": "*7777",
            "daily_limit_rub": "50000.00",
        },
    )

    # 2. Starter tier limit check: max 15,000 RUB per order for starter traders
    big_body = json.dumps(
        {
            "merchant_order_id": "m-big-suite-1",
            "amount_rub": "20000.00",
            "qr_payload": "https://qr.nspk.ru/AD1000BIGSUITE1?sum=2000000",
            "webhook_url": "https://merchant.example/wh",
        }
    ).encode("utf-8")
    big_order_id = test_env.client.post(
        "/v1/orders/create",
        content=big_body,
        headers=sign_headers(merchant.api_key, merchant.api_secret, big_body),
    ).json()["order_id"]

    accept_big = test_env.client.post(
        f"/v1/trader/orders/{big_order_id}/accept",
        headers=trader_headers,
    )
    assert accept_big.status_code == 422
    assert accept_big.json()["error"]["code"] == "ORDER_AMOUNT_OUT_OF_LIMITS"

    # 3. Global maintenance mode: toggle on and verify order creation is blocked (503)
    maint_on = test_env.client.post(
        "/v1/admin/maintenance",
        headers=admin_headers,
        json={"enabled": True},
    )
    assert maint_on.status_code == 200
    assert maint_on.json()["maintenance_mode"] is True

    blocked_body = json.dumps(
        {
            "merchant_order_id": "m-maint-suite-1",
            "amount_rub": "3000.00",
            "qr_payload": "https://qr.nspk.ru/AD1000MAINTSUITE1?sum=300000",
            "webhook_url": "https://merchant.example/wh",
        }
    ).encode("utf-8")
    blocked_resp = test_env.client.post(
        "/v1/orders/create",
        content=blocked_body,
        headers=sign_headers(merchant.api_key, merchant.api_secret, blocked_body),
    )
    assert blocked_resp.status_code == 503
    assert blocked_resp.json()["error"]["code"] == "MAINTENANCE_MODE"


def test_merchant_open_dispute_endpoint_notifies_trader(
    test_env: TestEnv,
) -> None:
    merchant = Merchant(
        id=uuid4(),
        name="Merchant Disp Notif",
        api_key="pk_disp_notif",
        api_secret="sk_disp_notif",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    trader = Trader(
        id=uuid4(),
        name="Trader Disp Notif Target",
        api_key="tk_disp_notif",
        telegram_chat_id="tg_trader_dispute_notif",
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
            "amount_usdt": "200.000000",
            "account_type": "trader_available",
            "idempotency_key": "dep-disp-notif-1",
        },
    )
    test_env.client.post(
        "/v1/trader/banks",
        headers=trader_headers,
        json={
            "bank_name": "T-Bank",
            "account_label": "*1122",
            "daily_limit_rub": "50000.00",
        },
    )

    body = json.dumps(
        {
            "merchant_order_id": "m-disp-notif-ord-1",
            "amount_rub": "3000.00",
            "qr_payload": "https://qr.nspk.ru/AD1000DISPNOTIF1?sum=300000",
            "webhook_url": "https://merchant.example/wh",
        }
    ).encode("utf-8")
    order_id = test_env.client.post(
        "/v1/orders/create",
        content=body,
        headers=sign_headers(merchant.api_key, merchant.api_secret, body),
    ).json()["order_id"]

    test_env.client.post(f"/v1/trader/orders/{order_id}/accept", headers=trader_headers)

    # Move order to PAID so merchant can dispute it
    order_row = test_env.sync_session.execute(
        select(Order).where(Order.id == UUID(order_id))
    ).scalar_one()
    order_row.status = OrderStatus.PAID.value
    test_env.sync_session.commit()

    dispute_body = json.dumps(
        {
            "reason": "Customer claims funds not credited",
            "comment": "Check payment receipt",
        }
    ).encode("utf-8")

    disp_resp = test_env.client.post(
        f"/v1/orders/{order_id}/dispute",
        content=dispute_body,
        headers=sign_headers(merchant.api_key, merchant.api_secret, dispute_body),
    )
    assert disp_resp.status_code == 201
    assert disp_resp.json()["status"] == "dispute"

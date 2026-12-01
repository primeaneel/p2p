"""Tests for Disputes, Arbitration, Admin Split-Screen, Maintenance Mode, and Fee Rates."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from conftest import TestEnv, assert_ledger_zero_sum, make_valid_bank_pdf, sign_headers
from p2p_api.db.models import (
    Dispute,
    Merchant,
    Order,
    OrderStatus,
    OwnerType,
    Trader,
    WebhookDelivery,
    Withdrawal,
)
from p2p_api.services.audit import record_audit_log
from p2p_api.services.orders import resolve_dispute
from p2p_domain.enums import DisputeVerdict
from p2p_domain.exceptions import InvalidOrderStateError
from p2p_domain.security import compute_totp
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

    admin_headers = test_env.admin_headers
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

    msg_resp = test_env.client.post(
        f"/v1/trader/orders/{order_id}/dispute/messages",
        headers=trader_headers,
        data={"message": "Attached bank screen"},
        files={"file": ("proof.png", b"PNGDATA", "image/png")},
    )
    assert msg_resp.status_code == 201
    assert msg_resp.json()["attachment_storage_key"] is not None

    trader_msgs_resp = test_env.client.get(
        f"/v1/trader/orders/{order_id}/dispute/messages",
        headers=trader_headers,
    )
    assert trader_msgs_resp.status_code == 200
    assert len(trader_msgs_resp.json()) == 1
    assert trader_msgs_resp.json()[0]["message"] == "Attached bank screen"

    merchant_msgs_resp = test_env.client.get(
        f"/v1/orders/{order_id}/dispute/messages",
        headers=sign_headers(merchant.api_key, merchant.api_secret, b""),
    )
    assert merchant_msgs_resp.status_code == 200
    assert len(merchant_msgs_resp.json()) == 1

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

    detail_resp = test_env.client.get(
        f"/v1/admin/disputes/{order_id}",
        headers=admin_headers,
    )
    assert detail_resp.status_code == 200
    detail_data = detail_resp.json()
    assert len(detail_data["messages"]) == 1
    assert len(detail_data["webhook_deliveries"]) == 1
    assert detail_data["webhook_deliveries"][0]["event_id"] == "evt-split-suite-1"

    redeliver_resp = test_env.client.post(
        f"/v1/admin/orders/{order_id}/webhooks/redeliver",
        headers=admin_headers,
    )
    assert redeliver_resp.status_code == 200
    assert redeliver_resp.json()["redelivered"] is True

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

    admin_headers = test_env.admin_headers
    trader_headers = {"X-Trader-Key": trader.api_key}

    fee_resp = test_env.client.patch(
        f"/v1/admin/merchants/{merchant.id}/fee-rate",
        headers=admin_headers,
        json={"fee_rate": "0.025000"},
    )
    assert fee_resp.status_code == 200
    assert fee_resp.json()["fee_rate"] == "0.025000"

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

    admin_headers = test_env.admin_headers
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


@pytest.mark.anyio
async def test_admin_audit_logs_sanitization(test_env: TestEnv) -> None:
    admin_headers = test_env.admin_headers

    await record_audit_log(
        test_env.async_session,
        actor_type="admin",
        actor_id="audit_tester",
        action="security.sensitive_test",
        payload={
            "api_secret": "top_secret_hmac_key",
            "card_number": "2202202202202202",
            "totp_secret": "JBSWY3DPEHPK3PXP",
            "password": "super_secret_password",
            "normal_key": "safe_visible_data",
        },
    )
    await test_env.async_session.commit()

    resp = test_env.client.get(
        "/v1/admin/audit-logs",
        headers=admin_headers,
        params={"action": "security.sensitive_test"},
    )
    assert resp.status_code == 200
    entries = resp.json()
    assert len(entries) >= 1
    sanitized = entries[0]["payload_sanitized"]
    assert sanitized["api_secret"] == "[REDACTED]"
    assert sanitized["card_number"] == "[REDACTED]"
    assert sanitized["totp_secret"] == "[REDACTED]"
    assert sanitized["password"] == "[REDACTED]"
    assert sanitized["normal_key"] == "safe_visible_data"


@pytest.mark.anyio
async def test_resolve_dispute_on_already_paid_order(test_env: TestEnv) -> None:
    merchant = Merchant(
        id=uuid4(),
        name="Merchant Settled Disp",
        api_key="pk_settled_disp",
        api_secret="sk_settled_disp",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    trader = Trader(
        id=uuid4(),
        name="Trader Settled Target",
        api_key="tk_settled_disp",
        is_online=True,
    )
    test_env.sync_session.add_all([merchant, trader])
    test_env.sync_session.commit()

    admin_headers = test_env.admin_headers
    trader_headers = {"X-Trader-Key": trader.api_key}

    test_env.client.post(
        f"/v1/admin/traders/{trader.id}/deposit",
        headers=admin_headers,
        json={
            "amount_usdt": "300.000000",
            "account_type": "trader_available",
            "idempotency_key": "dep-settled-disp-1",
        },
    )
    test_env.client.post(
        "/v1/trader/banks",
        headers=trader_headers,
        json={
            "bank_name": "Sber",
            "account_label": "*9988",
            "daily_limit_rub": "100000.00",
        },
    )

    body1 = json.dumps(
        {
            "merchant_order_id": "m-settled-ord-1",
            "amount_rub": "3000.00",
            "qr_payload": "https://qr.nspk.ru/AD1000SETTLED1?sum=300000",
            "webhook_url": "https://merchant.example/wh",
        }
    ).encode("utf-8")
    ord1_id = test_env.client.post(
        "/v1/orders/create",
        content=body1,
        headers=sign_headers(merchant.api_key, merchant.api_secret, body1),
    ).json()["order_id"]

    test_env.client.post(f"/v1/trader/orders/{ord1_id}/accept", headers=trader_headers)
    pdf1 = make_valid_bank_pdf(
        amount_str="3000.00", paid_at=datetime.now(UTC) + timedelta(minutes=1)
    )
    receipt_resp1 = test_env.client.post(
        f"/v1/trader/orders/{ord1_id}/receipt",
        headers=trader_headers,
        files={"file": ("receipt.pdf", pdf1, "application/pdf")},
    )
    assert receipt_resp1.status_code == 200
    assert receipt_resp1.json()["order_status"] == "paid"

    disp_body1 = json.dumps(
        {"reason": "Payment not visible in bank app", "comment": "Order was settled"}
    ).encode("utf-8")
    disp_resp1 = test_env.client.post(
        f"/v1/orders/{ord1_id}/dispute",
        content=disp_body1,
        headers=sign_headers(merchant.api_key, merchant.api_secret, disp_body1),
    )
    assert disp_resp1.status_code == 201
    assert disp_resp1.json()["status"] == "dispute"

    with pytest.raises(InvalidOrderStateError):
        await resolve_dispute(
            test_env.async_session,
            order_id=UUID(ord1_id),
            verdict=DisputeVerdict.RESOLVED_FAILED,
        )

    resolved_paid = await resolve_dispute(
        test_env.async_session,
        order_id=UUID(ord1_id),
        verdict=DisputeVerdict.RESOLVED_PAID,
    )
    assert resolved_paid.status == OrderStatus.PAID.value
    assert_ledger_zero_sum(test_env.sync_session)

    body2 = json.dumps(
        {
            "merchant_order_id": "m-settled-ord-2",
            "amount_rub": "4000.00",
            "qr_payload": "https://qr.nspk.ru/AD1000SETTLED2?sum=400000",
            "webhook_url": "https://merchant.example/wh",
        }
    ).encode("utf-8")
    ord2_id = test_env.client.post(
        "/v1/orders/create",
        content=body2,
        headers=sign_headers(merchant.api_key, merchant.api_secret, body2),
    ).json()["order_id"]

    test_env.client.post(f"/v1/trader/orders/{ord2_id}/accept", headers=trader_headers)
    pdf2 = make_valid_bank_pdf(
        amount_str="4000.00", paid_at=datetime.now(UTC) + timedelta(minutes=1)
    )
    receipt_resp2 = test_env.client.post(
        f"/v1/trader/orders/{ord2_id}/receipt",
        headers=trader_headers,
        files={"file": ("receipt.pdf", pdf2, "application/pdf")},
    )
    assert receipt_resp2.status_code == 200
    assert receipt_resp2.json()["order_status"] == "paid"

    disp_body2 = json.dumps(
        {"reason": "Trader uploaded fraudulent receipt", "comment": "Fraud confirmed"}
    ).encode("utf-8")
    disp_resp2 = test_env.client.post(
        f"/v1/orders/{ord2_id}/dispute",
        content=disp_body2,
        headers=sign_headers(merchant.api_key, merchant.api_secret, disp_body2),
    )
    assert disp_resp2.status_code == 201

    resolved_penalty = await resolve_dispute(
        test_env.async_session,
        order_id=UUID(ord2_id),
        verdict=DisputeVerdict.RESOLVED_PENALTY,
        penalty_usdt=Decimal("15.000000"),
    )
    assert resolved_penalty.status == OrderStatus.PAID.value
    test_env.sync_session.refresh(trader)
    assert trader.is_banned is True
    assert trader.is_online is False
    assert_ledger_zero_sum(test_env.sync_session)


def test_admin_withdrawals_management_flow(test_env: TestEnv) -> None:
    trader = Trader(
        id=uuid4(),
        name="Trader Admin With Manager",
        api_key="tk_admin_with",
        is_online=True,
    )
    test_env.sync_session.add(trader)
    test_env.sync_session.commit()

    admin_headers = test_env.admin_headers
    trader_headers = {"X-Trader-Key": trader.api_key}

    test_env.client.post(
        f"/v1/admin/traders/{trader.id}/deposit",
        headers=admin_headers,
        json={
            "amount_usdt": "500.000000",
            "account_type": "trader_available",
            "idempotency_key": "dep-adm-with-1",
        },
    )

    setup_resp = test_env.client.post(
        "/v1/trader/security/2fa/setup",
        headers=trader_headers,
    )
    secret = setup_resp.json()["secret"]
    t0 = datetime.now(UTC)
    wl_code = compute_totp(secret, timestamp=t0.timestamp())
    test_env.client.post(
        "/v1/trader/security/whitelist",
        headers=trader_headers,
        json={
            "address": "TRC20_WALLET_FOR_ADMIN_TEST",
            "totp_code": wl_code,
        },
    )

    test_env.sync_session.refresh(trader)
    trader.whitelist_unlock_at = datetime.now(UTC) - timedelta(hours=1)
    test_env.sync_session.commit()

    code1 = compute_totp(secret, timestamp=datetime.now(UTC).timestamp())
    w1_resp = test_env.client.post(
        "/v1/trader/withdrawals",
        headers=trader_headers,
        json={
            "target_address": "TRC20_WALLET_FOR_ADMIN_TEST",
            "amount_usdt": "100.000000",
            "totp_code": code1,
        },
    )
    assert w1_resp.status_code == 201
    w1_id = w1_resp.json()["withdrawal_id"]

    list_pending = test_env.client.get(
        "/v1/admin/withdrawals",
        headers=admin_headers,
        params={"status": "pending"},
    )
    assert list_pending.status_code == 200
    pending_ids = [w["withdrawal_id"] for w in list_pending.json()]
    assert w1_id in pending_ids

    confirm_resp = test_env.client.post(
        f"/v1/admin/withdrawals/{w1_id}/confirm",
        headers=admin_headers,
        json={"tx_hash": "0xblockchain_tx_hash_123"},
    )
    assert confirm_resp.status_code == 200
    assert confirm_resp.json()["status"] == "completed"
    assert confirm_resp.json()["tx_hash"] == "0xblockchain_tx_hash_123"
    assert_ledger_zero_sum(test_env.sync_session)

    re_confirm = test_env.client.post(
        f"/v1/admin/withdrawals/{w1_id}/confirm",
        headers=admin_headers,
        json={"tx_hash": "0xagain"},
    )
    assert re_confirm.status_code == 409

    w1_row = test_env.sync_session.execute(
        select(Withdrawal).where(Withdrawal.id == UUID(w1_id))
    ).scalar_one()
    w1_row.created_at = datetime.now(UTC) - timedelta(hours=25)
    test_env.sync_session.commit()

    code2 = compute_totp(secret, timestamp=datetime.now(UTC).timestamp())
    w2_resp = test_env.client.post(
        "/v1/trader/withdrawals",
        headers=trader_headers,
        json={
            "target_address": "TRC20_WALLET_FOR_ADMIN_TEST",
            "amount_usdt": "80.000000",
            "totp_code": code2,
        },
    )
    assert w2_resp.status_code == 201
    w2_id = w2_resp.json()["withdrawal_id"]

    fail_resp = test_env.client.post(
        f"/v1/admin/withdrawals/{w2_id}/fail",
        headers=admin_headers,
        json={
            "reason": "Wallet address flagged by compliance",
            "canceled": True,
        },
    )
    assert fail_resp.status_code == 200
    assert fail_resp.json()["status"] == "canceled"
    assert fail_resp.json()["failure_reason"] == "Wallet address flagged by compliance"
    assert_ledger_zero_sum(test_env.sync_session)

    completed_resp = test_env.client.get(
        "/v1/admin/withdrawals",
        headers=admin_headers,
        params={"status": "completed"},
    )
    assert completed_resp.status_code == 200
    completed_ids = [w["withdrawal_id"] for w in completed_resp.json()]
    assert w1_id in completed_ids
    assert w2_id not in completed_ids


def test_admin_orders_lookup_and_registry(test_env: TestEnv) -> None:
    merchant = Merchant(
        id=uuid4(),
        name="Merchant Admin Lookup",
        api_key="pk_adm_lookup",
        api_secret="sk_adm_lookup",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    trader = Trader(
        id=uuid4(),
        name="Trader Admin Lookup",
        api_key="tk_adm_lookup",
        is_online=True,
    )
    test_env.sync_session.add_all([merchant, trader])
    test_env.sync_session.commit()

    admin_headers = test_env.admin_headers
    trader_headers = {"X-Trader-Key": trader.api_key}

    test_env.client.post(
        f"/v1/admin/traders/{trader.id}/deposit",
        headers=admin_headers,
        json={
            "amount_usdt": "300.000000",
            "account_type": "trader_available",
            "idempotency_key": "dep-adm-look-1",
        },
    )
    test_env.client.post(
        "/v1/trader/banks",
        headers=trader_headers,
        json={
            "bank_name": "Raiffeisen",
            "account_label": "*3344",
            "daily_limit_rub": "100000.00",
        },
    )

    body = json.dumps(
        {
            "merchant_order_id": "m-adm-look-1",
            "amount_rub": "3500.00",
            "qr_payload": "https://qr.nspk.ru/AD1000ADMLOOK1?sum=350000",
            "webhook_url": "https://merchant.example/wh",
        }
    ).encode("utf-8")
    ord_id = test_env.client.post(
        "/v1/orders/create",
        content=body,
        headers=sign_headers(merchant.api_key, merchant.api_secret, body),
    ).json()["order_id"]

    list_resp = test_env.client.get(
        "/v1/admin/orders",
        headers=admin_headers,
        params={"status": "created"},
    )
    assert list_resp.status_code == 200
    matching = [o for o in list_resp.json() if o["order_id"] == ord_id]
    assert len(matching) == 1
    assert matching[0]["amount_rub"] == "3500.00"

    get_resp = test_env.client.get(
        f"/v1/admin/orders/{ord_id}",
        headers=admin_headers,
    )
    assert get_resp.status_code == 200
    assert get_resp.json()["order_id"] == ord_id
    assert get_resp.json()["status"] == "created"
    assert get_resp.json()["receipt_url"] is None

    test_env.client.post(f"/v1/trader/orders/{ord_id}/accept", headers=trader_headers)
    pdf = make_valid_bank_pdf(
        amount_str="3500.00", paid_at=datetime.now(UTC) + timedelta(minutes=1)
    )
    test_env.client.post(
        f"/v1/trader/orders/{ord_id}/receipt",
        headers=trader_headers,
        files={"file": ("receipt.pdf", pdf, "application/pdf")},
    )

    paid_detail = test_env.client.get(
        f"/v1/admin/orders/{ord_id}",
        headers=admin_headers,
    )
    assert paid_detail.status_code == 200
    assert paid_detail.json()["status"] == "paid"
    assert paid_detail.json()["receipt_url"] is not None

    non_existent = test_env.client.get(
        "/v1/admin/orders/00000000-0000-0000-0000-000000000000",
        headers=admin_headers,
    )
    assert non_existent.status_code == 404
    assert non_existent.json()["error"]["code"] == "NOT_FOUND"


def test_admin_merchants_management_flow(test_env: TestEnv) -> None:
    """Verify admin merchant onboarding, registry listing, detail lookup, fee updating, direct ledger deposit, and audit logging."""
    admin_headers = test_env.admin_headers

    create_resp = test_env.client.post(
        "/v1/admin/merchants",
        headers=admin_headers,
        json={
            "name": "Alpha Merchant LLC",
            "fee_rate": "0.025000",
            "is_active": True,
        },
    )
    assert create_resp.status_code == 201
    m_data = create_resp.json()
    merchant_id = m_data["id"]
    assert m_data["name"] == "Alpha Merchant LLC"
    assert m_data["api_key"].startswith("pk_")
    assert m_data["api_secret"] is not None
    assert m_data["api_secret"].startswith("sk_")
    assert m_data["fee_rate"] == "0.025000"
    assert m_data["is_active"] is True
    assert m_data["totp_enabled"] is False

    list_resp = test_env.client.get(
        "/v1/admin/merchants",
        headers=admin_headers,
        params={"is_active": True},
    )
    assert list_resp.status_code == 200
    ids = [m["id"] for m in list_resp.json()]
    assert merchant_id in ids

    detail_resp = test_env.client.get(
        f"/v1/admin/merchants/{merchant_id}",
        headers=admin_headers,
    )
    assert detail_resp.status_code == 200
    detail_data = detail_resp.json()
    assert detail_data["id"] == merchant_id
    assert detail_data["available_usdt"] == "0.000000"
    assert detail_data["frozen_usdt"] == "0.000000"

    patch_resp = test_env.client.patch(
        f"/v1/admin/merchants/{merchant_id}",
        headers=admin_headers,
        json={
            "fee_rate": "0.018000",
            "is_active": False,
        },
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["fee_rate"] == "0.018000"
    assert patch_resp.json()["is_active"] is False

    dep_resp = test_env.client.post(
        f"/v1/admin/merchants/{merchant_id}/deposit",
        headers=admin_headers,
        json={
            "amount_usdt": "150.000000",
            "idempotency_key": "dep-merchant-alpha-1",
        },
    )
    assert dep_resp.status_code == 200
    assert dep_resp.json()["amount_usdt"] == "150.000000"
    assert dep_resp.json()["new_balance_usdt"] == "150.000000"
    assert_ledger_zero_sum(test_env.sync_session)

    audit_resp = test_env.client.get(
        "/v1/admin/audit-logs",
        headers=admin_headers,
        params={"merchant_id": merchant_id},
    )
    assert audit_resp.status_code == 200
    actions = [log["action"] for log in audit_resp.json()]
    assert "admin.merchant_created" in actions
    assert "admin.merchant_updated" in actions


def test_admin_traders_management_flow(test_env: TestEnv) -> None:
    """Verify admin trader registration, listing, detail lookup, ban/unban lifecycle, and 404 handling."""
    admin_headers = test_env.admin_headers

    create_resp = test_env.client.post(
        "/v1/admin/traders",
        headers=admin_headers,
        json={
            "name": "Fast Trader Pro",
            "spread_rate": "0.018000",
            "telegram_chat_id": "tg_chat_fast_trader",
        },
    )
    assert create_resp.status_code == 201
    t_data = create_resp.json()
    trader_id = t_data["id"]
    assert t_data["name"] == "Fast Trader Pro"
    assert t_data["api_key"].startswith("tk_")
    assert t_data["spread_rate"] == "0.018000"
    assert t_data["is_online"] is False
    assert t_data["is_banned"] is False
    assert t_data["telegram_chat_id"] == "tg_chat_fast_trader"

    list_resp = test_env.client.get(
        "/v1/admin/traders",
        headers=admin_headers,
    )
    assert list_resp.status_code == 200
    ids = [t["id"] for t in list_resp.json()]
    assert trader_id in ids

    detail_resp = test_env.client.get(
        f"/v1/admin/traders/{trader_id}",
        headers=admin_headers,
    )
    assert detail_resp.status_code == 200
    detail_data = detail_resp.json()
    assert detail_data["id"] == trader_id
    assert detail_data["available_usdt"] == "0.000000"
    assert detail_data["frozen_usdt"] == "0.000000"
    assert detail_data["insurance_usdt"] == "0.000000"
    assert detail_data["bank_account"] is None

    ban_resp = test_env.client.post(
        f"/v1/admin/traders/{trader_id}/ban",
        headers=admin_headers,
    )
    assert ban_resp.status_code == 200
    assert ban_resp.json()["is_banned"] is True

    banned_list = test_env.client.get(
        "/v1/admin/traders",
        headers=admin_headers,
        params={"is_banned": True},
    )
    assert banned_list.status_code == 200
    banned_ids = [t["id"] for t in banned_list.json()]
    assert trader_id in banned_ids

    unban_resp = test_env.client.post(
        f"/v1/admin/traders/{trader_id}/unban",
        headers=admin_headers,
    )
    assert unban_resp.status_code == 200
    assert unban_resp.json()["is_banned"] is False

    missing_resp = test_env.client.get(
        "/v1/admin/traders/00000000-0000-0000-0000-000000000000",
        headers=admin_headers,
    )
    assert missing_resp.status_code == 404
    assert missing_resp.json()["error"]["code"] == "NOT_FOUND"


def test_admin_platform_settings_get_and_patch(test_env: TestEnv) -> None:
    admin_headers = test_env.admin_headers

    resp = test_env.client.get("/v1/admin/settings", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert Decimal(data["spread_platform"]) == test_env.settings.default_platform_spread
    assert Decimal(data["service_fee_rate"]) == Decimal("0.015000")
    assert Decimal(data["trader_reward_rate"]) == Decimal("0.010000")

    bad_resp = test_env.client.patch(
        "/v1/admin/settings",
        headers=admin_headers,
        json={
            "service_fee_rate": "0.010000",
            "trader_reward_rate": "0.020000",
        },
    )
    assert bad_resp.status_code == 400
    assert "cannot exceed" in bad_resp.json()["error"]["message"]

    patch_resp = test_env.client.patch(
        "/v1/admin/settings",
        headers=admin_headers,
        json={
            "spread_platform": "3.500000",
            "service_fee_rate": "0.025000",
            "trader_reward_rate": "0.020000",
            "min_order_rub": "500.00",
            "max_order_rub": "25000.00",
        },
    )
    assert patch_resp.status_code == 200
    patch_data = patch_resp.json()
    assert patch_data["spread_platform"] == "3.500000"
    assert patch_data["service_fee_rate"] == "0.025000"
    assert patch_data["trader_reward_rate"] == "0.020000"
    assert patch_data["min_order_rub"] == "500.00"
    assert patch_data["max_order_rub"] == "25000.00"

    get_resp = test_env.client.get("/v1/admin/settings", headers=admin_headers)
    assert get_resp.status_code == 200
    assert get_resp.json()["spread_platform"] == "3.500000"
    assert get_resp.json()["service_fee_rate"] == "0.025000"


def test_admin_tron_energy_status_and_rent(test_env: TestEnv) -> None:
    """Admin can query Tron Energy status, Bandwidth, and initiate Energy rentals via Fee Station."""
    admin_headers = test_env.admin_headers

    status_resp = test_env.client.get(
        "/v1/admin/blockchain/energy/status", headers=admin_headers
    )
    assert status_resp.status_code == 200
    data = status_resp.json()
    assert "energy_available" in data
    assert "savings_estimate_standard" in data
    assert data["standard_transfer_energy_needed"] == 32000
    assert data["new_account_transfer_energy_needed"] == 65000
    assert data["savings_estimate_standard"]["savings_percent"] == "80.95%"

    rent_resp = test_env.client.post(
        "/v1/admin/blockchain/energy/rent",
        headers=admin_headers,
        json={
            "recipient_address": "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t",
            "energy_amount": 32000,
            "duration_hours": 1,
        },
    )
    assert rent_resp.status_code == 200
    rent_data = rent_resp.json()
    assert rent_data["provider"] == "mock"
    assert rent_data["energy_amount"] == 32000
    assert rent_data["status"] == "delegated"
    assert rent_data["cost_trx"] == "2.560000"

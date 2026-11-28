"""Tests for Merchant Portal: Balances, Order Registry, Analytics, and USDT Withdrawals."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from conftest import TestEnv, assert_ledger_zero_sum, make_valid_bank_pdf, sign_headers
from p2p_api.db.models import AccountType, Merchant, OwnerType, Trader
from p2p_api.services.finance_ops import (
    configure_whitelist_address,
    confirm_withdrawal,
    deposit_owner_usdt,
    fail_withdrawal,
    request_withdrawal,
    setup_owner_totp,
)
from p2p_domain.security import compute_totp


def test_merchant_order_registry_analytics_and_admin_pnl(
    test_env: TestEnv,
) -> None:
    merchant = Merchant(
        id=uuid4(),
        name="Portal Shop",
        api_key="pk_portal_01",
        api_secret="sk_portal_sec_01",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    trader = Trader(
        id=uuid4(),
        name="Portal Trader",
        api_key="tk_portal_01",
        spread_rate=Decimal("0.015000"),
    )
    test_env.sync_session.add_all([merchant, trader])
    test_env.sync_session.commit()

    admin_headers = {"X-Admin-Key": test_env.settings.admin_api_key}
    trader_headers = {"X-Trader-Key": trader.api_key}

    # Fund trader & set up bank
    test_env.client.post(
        f"/v1/admin/traders/{trader.id}/deposit",
        headers=admin_headers,
        json={
            "amount_usdt": "300.000000",
            "account_type": "trader_available",
            "idempotency_key": "dep-portal-1",
        },
    )
    test_env.client.post(
        "/v1/trader/banks",
        headers=trader_headers,
        json={
            "bank_name": "Tinkoff",
            "account_label": "*7788",
            "daily_limit_rub": "100000.00",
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

    # Create order & complete payment cycle
    body = json.dumps(
        {
            "merchant_order_id": "m-portal-001",
            "amount_rub": "5000.00",
            "qr_payload": "https://qr.nspk.ru/AD1000PORTAL01?sum=500000",
            "webhook_url": "https://merchant.example/wh",
        }
    ).encode("utf-8")
    create_resp = test_env.client.post(
        "/v1/orders/create",
        content=body,
        headers=sign_headers(merchant.api_key, merchant.api_secret, body),
    )
    order_id = create_resp.json()["order_id"]

    test_env.client.post(f"/v1/trader/orders/{order_id}/accept", headers=trader_headers)
    test_env.client.post(
        f"/v1/trader/orders/{order_id}/awaiting-receipt", headers=trader_headers
    )
    pdf_bytes = make_valid_bank_pdf(
        amount_str="5000.00",
        paid_at=datetime.now(UTC) + timedelta(minutes=1),
    )
    test_env.client.post(
        f"/v1/trader/orders/{order_id}/receipt",
        headers=trader_headers,
        files={"file": ("receipt.pdf", pdf_bytes, "application/pdf")},
    )

    # 1. Merchant analytics
    analytics_resp = test_env.client.get(
        "/v1/merchant/analytics",
        headers=sign_headers(merchant.api_key, merchant.api_secret, b""),
    )
    assert analytics_resp.status_code == 200
    assert analytics_resp.json()["daily"]["paid_orders"] == 1
    assert analytics_resp.json()["daily"]["turnover_rub"] == "5000.00"

    # 2. Merchant order registry with presigned receipt URL
    portal_orders_resp = test_env.client.get(
        "/v1/merchant/orders?q=m-portal-001",
        headers=sign_headers(merchant.api_key, merchant.api_secret, b""),
    )
    assert portal_orders_resp.status_code == 200
    orders_list = portal_orders_resp.json()
    assert len(orders_list) == 1
    assert orders_list[0]["receipt_url"].startswith("https://")

    # 3. Admin PnL and audit logs
    pnl_resp = test_env.client.get("/v1/admin/reports/pnl", headers=admin_headers)
    assert pnl_resp.status_code == 200
    assert pnl_resp.json()["paid_orders_count"] == 1
    assert Decimal(pnl_resp.json()["total_platform_fees_usdt"]) > Decimal("0")

    audit_resp = test_env.client.get(
        f"/v1/admin/audit-logs?order_id={order_id}",
        headers=admin_headers,
    )
    assert audit_resp.status_code == 200
    assert len(audit_resp.json()) >= 4

    assert_ledger_zero_sum(test_env.sync_session)


@pytest.mark.anyio
async def test_owner_withdrawals_totp_whitelist_and_cooldown(
    test_env: TestEnv,
) -> None:
    merchant = Merchant(
        id=uuid4(),
        name="Merchant Withdraw",
        api_key="pk_with",
        api_secret="sk_with",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    trader = Trader(
        id=uuid4(),
        name="Trader Withdraw",
        api_key="tk_with",
        is_online=True,
    )
    test_env.sync_session.add_all([merchant, trader])
    test_env.sync_session.commit()

    # Deposit funds to trader
    await deposit_owner_usdt(
        test_env.async_session,
        owner_type=OwnerType.TRADER,
        owner_id=trader.id,
        amount_usdt=Decimal("200.000000"),
        account_type=AccountType.TRADER_AVAILABLE,
        idempotency_key="dep-w-avail-test",
    )
    await deposit_owner_usdt(
        test_env.async_session,
        owner_type=OwnerType.TRADER,
        owner_id=trader.id,
        amount_usdt=Decimal("100.000000"),
        account_type=AccountType.TRADER_INSURANCE,
        idempotency_key="dep-w-ins-test",
    )

    secret, _ = await setup_owner_totp(
        test_env.async_session, owner_type=OwnerType.TRADER, owner_id=trader.id
    )
    t0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
    code_t0 = compute_totp(secret, timestamp=t0.timestamp())

    # Whitelist address added at t0
    await configure_whitelist_address(
        test_env.async_session,
        settings=test_env.settings,
        owner_type=OwnerType.TRADER,
        owner_id=trader.id,
        address="TRC20_TEST_WALLET_12345",
        totp_code=code_t0,
        now=t0,
    )

    # 1. Attempting withdrawal before 24h delay -> WHITELIST_LOCKED
    t_locked = t0 + timedelta(hours=2)
    code_locked = compute_totp(secret, timestamp=t_locked.timestamp())
    with pytest.raises(Exception) as locked_exc:
        await request_withdrawal(
            test_env.async_session,
            settings=test_env.settings,
            owner_type=OwnerType.TRADER,
            owner_id=trader.id,
            target_address="TRC20_TEST_WALLET_12345",
            amount_usdt=Decimal("60.000000"),
            totp_code=code_locked,
            now=t_locked,
        )
    assert getattr(locked_exc.value, "code", None) == "WHITELIST_LOCKED"

    # 2. Attempting withdrawal below min amount (20 USDT) -> WITHDRAWAL_POLICY_VIOLATION
    t_unlocked = t0 + timedelta(hours=25)
    code_unlocked = compute_totp(secret, timestamp=t_unlocked.timestamp())
    with pytest.raises(Exception) as min_exc:
        await request_withdrawal(
            test_env.async_session,
            settings=test_env.settings,
            owner_type=OwnerType.TRADER,
            owner_id=trader.id,
            target_address="TRC20_TEST_WALLET_12345",
            amount_usdt=Decimal("10.000000"),
            totp_code=code_unlocked,
            now=t_unlocked,
        )
    assert getattr(min_exc.value, "code", None) == "WITHDRAWAL_POLICY_VIOLATION"

    # 3. Successful withdrawal request
    w1 = await request_withdrawal(
        test_env.async_session,
        settings=test_env.settings,
        owner_type=OwnerType.TRADER,
        owner_id=trader.id,
        target_address="TRC20_TEST_WALLET_12345",
        amount_usdt=Decimal("60.000000"),
        totp_code=code_unlocked,
        now=t_unlocked,
    )

    # 4. Attempting another withdrawal within cooldown window -> WITHDRAWAL_POLICY_VIOLATION
    t_second = t_unlocked + timedelta(minutes=10)
    code_second = compute_totp(secret, timestamp=t_second.timestamp())
    with pytest.raises(Exception) as cooldown_exc:
        await request_withdrawal(
            test_env.async_session,
            settings=test_env.settings,
            owner_type=OwnerType.TRADER,
            owner_id=trader.id,
            target_address="TRC20_TEST_WALLET_12345",
            amount_usdt=Decimal("60.000000"),
            totp_code=code_second,
            now=t_second,
        )
    assert getattr(cooldown_exc.value, "code", None) == "WITHDRAWAL_POLICY_VIOLATION"

    # Confirm withdrawal
    confirmed = await confirm_withdrawal(
        test_env.async_session, withdrawal_id=w1.id, tx_hash="0xabc123", now=t_unlocked
    )
    assert confirmed.status == "completed"

    # 5. Merchant withdrawal failure and funds rollback
    await deposit_owner_usdt(
        test_env.async_session,
        owner_type=OwnerType.MERCHANT,
        owner_id=merchant.id,
        amount_usdt=Decimal("100.000000"),
        account_type=AccountType.MERCHANT_AVAILABLE,
        idempotency_key="dep-m-avail-test",
    )
    m_secret, _ = await setup_owner_totp(
        test_env.async_session, owner_type=OwnerType.MERCHANT, owner_id=merchant.id
    )
    m_code = compute_totp(m_secret, timestamp=t0.timestamp())
    await configure_whitelist_address(
        test_env.async_session,
        settings=test_env.settings,
        owner_type=OwnerType.MERCHANT,
        owner_id=merchant.id,
        address="TRC20_MERCHANT_99999",
        totp_code=m_code,
        now=t0,
    )
    m_code2 = compute_totp(m_secret, timestamp=t_unlocked.timestamp())
    w_m = await request_withdrawal(
        test_env.async_session,
        settings=test_env.settings,
        owner_type=OwnerType.MERCHANT,
        owner_id=merchant.id,
        target_address="TRC20_MERCHANT_99999",
        amount_usdt=Decimal("80.000000"),
        totp_code=m_code2,
        now=t_unlocked,
    )
    failed_w = await fail_withdrawal(
        test_env.async_session, withdrawal_id=w_m.id, reason="RPC node timeout"
    )
    assert failed_w.status == "failed"

    assert_ledger_zero_sum(test_env.sync_session)


def test_merchant_portal_get_order_by_id(test_env: TestEnv) -> None:
    merchant = Merchant(
        id=uuid4(),
        name="Portal Shop Detail",
        api_key="pk_portal_det_01",
        api_secret="sk_portal_sec_det_01",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    test_env.sync_session.add(merchant)
    test_env.sync_session.commit()

    body = json.dumps(
        {
            "merchant_order_id": "m-portal-det-001",
            "amount_rub": "3000.00",
            "qr_payload": "https://qr.nspk.ru/AD1000PORTALDET01?sum=300000",
            "webhook_url": "https://merchant.example/wh",
        }
    ).encode("utf-8")
    create_resp = test_env.client.post(
        "/v1/orders/create",
        content=body,
        headers=sign_headers(merchant.api_key, merchant.api_secret, body),
    )
    assert create_resp.status_code == 201
    order_id = create_resp.json()["order_id"]

    resp = test_env.client.get(
        f"/v1/merchant/orders/{order_id}",
        headers=sign_headers(merchant.api_key, merchant.api_secret, b""),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["order_id"] == order_id
    assert data["merchant_order_id"] == "m-portal-det-001"
    assert data["amount_rub"] == "3000.00"
    assert data["status"] == "created"


def test_merchant_profile_and_balances(test_env: TestEnv) -> None:
    merchant = Merchant(
        id=uuid4(),
        name="Merchant Profile Corp",
        api_key="pk_merchant_prof_01",
        api_secret="sk_merchant_prof_sec_01",
        fee_rate=Decimal("0.025000"),
        is_active=True,
    )
    test_env.sync_session.add(merchant)
    test_env.sync_session.commit()

    headers = sign_headers(merchant.api_key, merchant.api_secret, b"")

    # 1. Check profile endpoint
    prof_resp = test_env.client.get("/v1/merchant/profile", headers=headers)
    assert prof_resp.status_code == 200
    prof = prof_resp.json()
    assert prof["merchant_id"] == str(merchant.id)
    assert prof["name"] == "Merchant Profile Corp"
    assert prof["fee_rate"] == "0.025000"
    assert prof["is_active"] is True
    assert prof["available_usdt"] == "0.000000"
    assert prof["frozen_usdt"] == "0.000000"
    assert prof["has_totp_enabled"] is False

    # 2. Check balances endpoint
    bal_resp = test_env.client.get("/v1/merchant/balances", headers=headers)
    assert bal_resp.status_code == 200
    bal = bal_resp.json()
    assert bal["available_usdt"] == "0.000000"
    assert bal["frozen_usdt"] == "0.000000"

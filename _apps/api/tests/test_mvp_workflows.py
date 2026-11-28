"""End-to-end MVP workflow tests (Trader, Merchant Portal, Withdrawals, Disputes, Admin)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import fakeredis
import pytest
from fastapi.testclient import TestClient
from p2p_api.api.deps import get_redis
from p2p_api.core.config import Settings
from p2p_api.db.base import Base
from p2p_api.db.models import (
    AccountType,
    Dispute,
    LedgerDirection,
    LedgerEntry,
    Merchant,
    Order,
    OrderStatus,
    OwnerType,
    Trader,
    WebhookDelivery,
)
from p2p_api.db.session import get_db_session
from p2p_api.main import create_app
from p2p_api.services.finance_ops import (
    configure_whitelist_address,
    confirm_withdrawal,
    deposit_owner_usdt,
    fail_withdrawal,
    request_withdrawal,
    setup_owner_totp,
)
from p2p_api.services.orders import resolve_dispute
from p2p_domain.enums import DisputeVerdict
from p2p_domain.security import compute_hmac_sha256, compute_totp
from pytest_mock import MockerFixture
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool


class _AsyncSessionAdapter:
    """Minimal AsyncSession-compatible wrapper over a synchronous SQLAlchemy Session for SQLite tests."""

    def __init__(self, sync_session: Session) -> None:
        self._sync = sync_session

    def add(self, instance: object) -> None:
        self._sync.add(instance)

    async def execute(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        return self._sync.execute(statement, *args, **kwargs)

    async def flush(self, objects: Sequence[Any] | None = None) -> None:
        self._sync.flush(objects)

    async def commit(self) -> None:
        self._sync.commit()

    async def refresh(self, instance: object) -> None:
        self._sync.refresh(instance)

    async def rollback(self) -> None:
        self._sync.rollback()


def _make_fake_redis(mocker: MockerFixture) -> fakeredis.FakeAsyncRedis:
    """Create a FakeAsyncRedis instance with Lua lock-release emulated via pytest-mock."""
    fake_redis = fakeredis.FakeAsyncRedis(decode_responses=True)

    async def _eval_release_lock(
        _script: str,
        _numkeys: int,
        key: str,
        token: str,
    ) -> int:
        if await fake_redis.get(key) == token:
            return int(await fake_redis.delete(key))
        return 0

    mocker.patch.object(fake_redis, "eval", side_effect=_eval_release_lock)
    return fake_redis


def _make_valid_bank_pdf(*, amount_str: str = "5000.00", paid_at: datetime) -> bytes:
    """Build a valid in-memory PDF receipt passing p2p_domain.pdf_receipt checks."""
    text_line = f"Amount: {amount_str} {paid_at.strftime('%d.%m.%Y %H:%M:%S')}"
    stream_body = f"BT /F1 12 Tf 72 720 Td ({text_line}) Tj ET"
    objects = [
        "1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        "2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        "3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        "/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
        "4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        f"5 0 obj << /Length {len(stream_body.encode('latin-1'))} >>\n"
        f"stream\n{stream_body}\nendstream\nendobj\n",
        "6 0 obj << /Producer (Tinkoff Bank Receipt Service) /Creator (T-Bank Core) >> endobj\n",
    ]
    offsets: list[int] = []
    body = bytearray(b"%PDF-1.4\n")
    for obj in objects:
        offsets.append(len(body))
        body.extend(obj.encode("latin-1"))
    xref_pos = len(body)
    body.extend(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    body.extend(b"0000000000 65535 f \n")
    for offset in offsets:
        body.extend(f"{offset:010d} 00000 n \n".encode("latin-1"))
    body.extend(
        (
            f"trailer << /Size {len(objects) + 1} /Root 1 0 R /Info 6 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("latin-1")
    )
    return bytes(body)


def _create_test_env(mocker: MockerFixture):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    sync_session = factory()
    async_session = _AsyncSessionAdapter(sync_session)
    fake_redis = _make_fake_redis(mocker)

    settings = Settings(
        otel_enabled=False,
        admin_api_key="adm_test_secret",
        default_exchange_rate=Decimal("90.000000"),
        default_platform_spread=Decimal("2.500000"),
    )
    app = create_app(settings)

    async def _override_session():
        yield async_session

    async def _override_redis():
        return fake_redis

    app.dependency_overrides[get_db_session] = _override_session
    app.dependency_overrides[get_redis] = _override_redis

    webhooks_sent: list[dict[str, Any]] = []

    def _capture_webhook(**kwargs: Any) -> None:
        webhooks_sent.append(kwargs)

    mocker.patch(
        "p2p_api.api.v1.orders.enqueue_order_webhook",
        side_effect=_capture_webhook,
    )
    mocker.patch(
        "p2p_api.services.orders.enqueue_order_webhook",
        side_effect=_capture_webhook,
    )
    mocker.patch(
        "p2p_api.tasks.webhooks.enqueue_order_webhook",
        side_effect=_capture_webhook,
    )

    async def _fake_upload_receipt(
        _self: Any,
        *,
        order_id: UUID,
        pdf_bytes: bytes,
        mime_type: str = "application/pdf",
    ) -> str:
        del pdf_bytes, mime_type
        return f"receipts/{order_id}/{uuid4()}.pdf"

    async def _fake_upload_attachment(
        _self: Any,
        *,
        order_id: UUID,
        content: bytes,
        content_type: str,
        filename: str,
    ) -> str:
        del content, content_type
        return f"disputes/{order_id}/{filename}"

    async def _fake_presign(_self: Any, storage_key: str) -> str:
        return f"https://minio.local/p2p-receipts/{storage_key}?sig=ok"

    mocker.patch(
        "p2p_api.services.storage.S3ReceiptStorage.upload_receipt_pdf",
        new=_fake_upload_receipt,
    )
    mocker.patch(
        "p2p_api.services.storage.S3ReceiptStorage.upload_dispute_attachment",
        new=_fake_upload_attachment,
    )
    mocker.patch(
        "p2p_api.services.storage.S3ReceiptStorage.get_presigned_receipt_url",
        new=_fake_presign,
    )

    telegram_alerts_sent: list[dict[str, Any]] = []

    async def _fake_send_telegram(
        *,
        settings: Any,
        chat_id: str,
        text: str,
    ) -> bool:
        del settings
        telegram_alerts_sent.append({"chat_id": chat_id, "text": text})
        return True

    mocker.patch(
        "p2p_api.services.notifications.send_telegram_alert",
        side_effect=_fake_send_telegram,
    )

    return (
        app,
        async_session,
        sync_session,
        fake_redis,
        settings,
        webhooks_sent,
        telegram_alerts_sent,
    )


def _sign_headers(api_key: str, api_secret: str, body: bytes) -> dict[str, str]:
    return {
        "X-Api-Key": api_key,
        "X-Signature": compute_hmac_sha256(secret=api_secret, raw_body=body),
        "Content-Type": "application/json",
    }


def _assert_ledger_zero_sum(sync_session: Session) -> None:
    rows = sync_session.execute(
        select(
            LedgerEntry.transaction_id,
            LedgerEntry.direction,
            func.sum(LedgerEntry.amount_usdt),
        ).group_by(LedgerEntry.transaction_id, LedgerEntry.direction)
    ).all()
    by_tx: dict[UUID, dict[str, Decimal]] = {}
    for tx_id, direction, total in rows:
        by_tx.setdefault(tx_id, {})[direction] = Decimal(str(total))
    for tx_id, sums in by_tx.items():
        assert sums.get(LedgerDirection.DEBIT.value, Decimal("0")) == sums.get(
            LedgerDirection.CREDIT.value, Decimal("0")
        ), f"Unbalanced transaction {tx_id}"


def test_full_mvp_order_trader_settlement_and_merchant_portal(
    mocker: MockerFixture,
) -> None:
    app, _async_session, sync_session, _redis, _settings, webhooks, telegram_alerts = (
        _create_test_env(mocker)
    )
    merchant = Merchant(
        id=uuid4(),
        name="Shop MVP",
        api_key="pk_mvp_1",
        api_secret="sk_mvp_secret_1",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    trader = Trader(
        id=uuid4(),
        name="Trader Starter",
        api_key="tk_mvp_1",
        spread_rate=Decimal("0.015000"),
    )
    sync_session.add_all([merchant, trader])
    sync_session.commit()

    admin_headers = {"X-Admin-Key": "adm_test_secret"}
    trader_headers = {"X-Trader-Key": "tk_mvp_1"}

    with TestClient(app) as client:
        dep_resp = client.post(
            f"/v1/admin/traders/{trader.id}/deposit",
            headers=admin_headers,
            json={
                "amount_usdt": "200.000000",
                "account_type": "trader_available",
                "idempotency_key": "dep-1",
            },
        )
        assert dep_resp.status_code == 200
        assert dep_resp.json()["balance_usdt"] == "200.000000"

        bank_resp = client.post(
            "/v1/trader/banks",
            headers=trader_headers,
            json={
                "bank_name": "Tinkoff",
                "account_label": "*1234",
                "daily_limit_rub": "50000.00",
            },
        )
        assert bank_resp.status_code == 201

        shift_resp = client.post(
            "/v1/trader/shift",
            headers=trader_headers,
            json={
                "is_online": True,
                "min_order_rub": "1000.00",
                "max_order_rub": "15000.00",
            },
        )
        assert shift_resp.status_code == 200
        assert shift_resp.json()["is_online"] is True

        # Trader links Telegram chat ID ([MVP] §4.2)
        tg_resp = client.post(
            "/v1/trader/telegram",
            headers=trader_headers,
            json={"telegram_chat_id": "777888999"},
        )
        assert tg_resp.status_code == 200
        assert tg_resp.json()["telegram_chat_id"] == "777888999"

        # Trader profile reflects linked Telegram
        me_resp = client.get("/v1/trader/me", headers=trader_headers)
        assert me_resp.status_code == 200
        assert me_resp.json()["telegram_chat_id"] == "777888999"

        create_body = json.dumps(
            {
                "merchant_order_id": "m-mvp-001",
                "amount_rub": "5000.00",
                "qr_payload": "https://qr.nspk.ru/AD1000MVP1?sum=500000",
                "webhook_url": "https://merchant.example.com/wh",
            }
        ).encode("utf-8")
        create_resp = client.post(
            "/v1/orders/create",
            content=create_body,
            headers=_sign_headers(merchant.api_key, merchant.api_secret, create_body),
        )
        assert create_resp.status_code == 201
        order_id = create_resp.json()["order_id"]

        pool_resp = client.get("/v1/trader/orders/pool", headers=trader_headers)
        assert pool_resp.status_code == 200
        assert len(pool_resp.json()) == 1

        accept_resp = client.post(
            f"/v1/trader/orders/{order_id}/accept", headers=trader_headers
        )
        assert accept_resp.status_code == 200
        assert accept_resp.json()["status"] == "processing"

        # Trader inspects single order details by ID
        order_detail_resp = client.get(
            f"/v1/trader/orders/{order_id}",
            headers=trader_headers,
        )
        assert order_detail_resp.status_code == 200
        assert order_detail_resp.json()["order_id"] == str(order_id)
        assert order_detail_resp.json()["status"] == "processing"

        # Trader fetches QR payload and 1-click mobile deep link ([MVP] §4.2)
        qr_resp = client.get(
            f"/v1/trader/orders/{order_id}/qr",
            headers=trader_headers,
        )
        assert qr_resp.status_code == 200
        assert qr_resp.json()["order_id"] == str(order_id)
        assert qr_resp.json()["deep_link"] == "https://qr.nspk.ru/AD1000MVP1?sum=500000"
        assert qr_resp.json()["amount_rub"] == "5000.00"

        await_resp = client.post(
            f"/v1/trader/orders/{order_id}/awaiting-receipt",
            headers=trader_headers,
        )
        assert await_resp.status_code == 200
        assert await_resp.json()["status"] == "awaiting_receipt"

        pdf_bytes = _make_valid_bank_pdf(
            amount_str="5000.00",
            paid_at=datetime.now(UTC) + timedelta(minutes=1),
        )
        receipt_resp = client.post(
            f"/v1/trader/orders/{order_id}/receipt",
            headers=trader_headers,
            files={"file": ("receipt.pdf", pdf_bytes, "application/pdf")},
        )
        assert receipt_resp.status_code == 200
        assert receipt_resp.json()["order_status"] == "paid"
        assert receipt_resp.json()["verification_status"] == "verified"

        analytics_resp = client.get(
            "/v1/merchant/analytics",
            headers=_sign_headers(merchant.api_key, merchant.api_secret, b""),
        )
        assert analytics_resp.status_code == 200
        assert analytics_resp.json()["daily"]["paid_orders"] == 1
        assert analytics_resp.json()["daily"]["turnover_rub"] == "5000.00"

        portal_orders_resp = client.get(
            "/v1/merchant/orders?q=m-mvp-001",
            headers=_sign_headers(merchant.api_key, merchant.api_secret, b""),
        )
        assert portal_orders_resp.status_code == 200
        assert portal_orders_resp.json()[0]["receipt_url"].startswith("https://")

        pnl_resp = client.get("/v1/admin/reports/pnl", headers=admin_headers)
        assert pnl_resp.status_code == 200
        assert pnl_resp.json()["paid_orders_count"] == 1
        assert Decimal(pnl_resp.json()["total_platform_fees_usdt"]) > Decimal("0")

        audit_resp = client.get(
            f"/v1/admin/audit-logs?order_id={order_id}", headers=admin_headers
        )
        assert audit_resp.status_code == 200
        assert len(audit_resp.json()) >= 4

    assert [w["status"] for w in webhooks] == [
        "created",
        "processing",
        "awaiting_receipt",
        "paid",
    ]
    assert webhooks[-1]["receipt_url"] is not None
    assert len(telegram_alerts) >= 2
    assert any(a["chat_id"] == "777888999" for a in telegram_alerts)
    _assert_ledger_zero_sum(sync_session)


def test_trader_cancel_reroute_and_hourly_limit(
    mocker: MockerFixture,
) -> None:
    app, _async_session, sync_session, _redis, _settings, _webhooks, _telegram = (
        _create_test_env(mocker)
    )
    merchant = Merchant(
        id=uuid4(),
        name="Shop Cancel",
        api_key="pk_cancel",
        api_secret="sk_cancel",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    trader = Trader(
        id=uuid4(),
        name="Canceler",
        api_key="tk_cancel",
        is_online=True,
    )
    sync_session.add_all([merchant, trader])
    sync_session.commit()

    trader_headers = {"X-Trader-Key": "tk_cancel"}
    admin_headers = {"X-Admin-Key": "adm_test_secret"}

    with TestClient(app) as client:
        client.post(
            f"/v1/admin/traders/{trader.id}/deposit",
            headers=admin_headers,
            json={
                "amount_usdt": "500.000000",
                "account_type": "trader_available",
                "idempotency_key": "dep-cancel",
            },
        )
        client.post(
            "/v1/trader/banks",
            headers=trader_headers,
            json={
                "bank_name": "Sber",
                "account_label": "*9999",
                "daily_limit_rub": "100000.00",
            },
        )

        for i in range(4):
            body = json.dumps(
                {
                    "merchant_order_id": f"m-cancel-{i}",
                    "amount_rub": "2000.00",
                    "qr_payload": f"https://qr.nspk.ru/AD1000C{i}?sum=200000",
                    "webhook_url": "https://merchant.example.com/wh",
                }
            ).encode("utf-8")
            ord_id = client.post(
                "/v1/orders/create",
                content=body,
                headers=_sign_headers(merchant.api_key, merchant.api_secret, body),
            ).json()["order_id"]

            acc = client.post(
                f"/v1/trader/orders/{ord_id}/accept", headers=trader_headers
            )
            assert acc.status_code == 200
            cancel = client.post(
                f"/v1/trader/orders/{ord_id}/cancel", headers=trader_headers
            )
            if i < 3:
                assert cancel.status_code == 200
                assert cancel.json()["status"] == "created"
            else:
                assert cancel.status_code == 429
                assert cancel.json()["error"]["code"] == "TOO_MANY_CANCELLATIONS"

    _assert_ledger_zero_sum(sync_session)


@pytest.mark.anyio
async def test_withdrawals_2fa_whitelist_and_dispute_verdicts(
    mocker: MockerFixture,
) -> None:
    app, async_session, sync_session, _redis, settings, _webhooks, _telegram = (
        _create_test_env(mocker)
    )
    merchant = Merchant(
        id=uuid4(),
        name="Shop W",
        api_key="pk_w",
        api_secret="sk_w",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    trader = Trader(
        id=uuid4(),
        name="Trader W",
        api_key="tk_w",
        is_online=True,
    )
    sync_session.add_all([merchant, trader])
    sync_session.commit()

    await deposit_owner_usdt(
        async_session,
        owner_type=OwnerType.TRADER,
        owner_id=trader.id,
        amount_usdt=Decimal("200.000000"),
        account_type=AccountType.TRADER_AVAILABLE,
        idempotency_key="dep-w-avail",
    )
    await deposit_owner_usdt(
        async_session,
        owner_type=OwnerType.TRADER,
        owner_id=trader.id,
        amount_usdt=Decimal("100.000000"),
        account_type=AccountType.TRADER_INSURANCE,
        idempotency_key="dep-w-ins",
    )

    secret, _ = await setup_owner_totp(
        async_session, owner_type=OwnerType.TRADER, owner_id=trader.id
    )
    t0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
    code_t0 = compute_totp(secret, timestamp=t0.timestamp())
    await configure_whitelist_address(
        async_session,
        settings=settings,
        owner_type=OwnerType.TRADER,
        owner_id=trader.id,
        address="TRC20_TEST_WALLET_12345",
        totp_code=code_t0,
        now=t0,
    )

    t_locked = t0 + timedelta(hours=2)
    code_locked = compute_totp(secret, timestamp=t_locked.timestamp())
    with pytest.raises(Exception) as locked_exc:
        await request_withdrawal(
            async_session,
            settings=settings,
            owner_type=OwnerType.TRADER,
            owner_id=trader.id,
            target_address="TRC20_TEST_WALLET_12345",
            amount_usdt=Decimal("60.000000"),
            totp_code=code_locked,
            now=t_locked,
        )
    assert getattr(locked_exc.value, "code", None) == "WHITELIST_LOCKED"

    t_unlocked = t0 + timedelta(hours=25)
    code_unlocked = compute_totp(secret, timestamp=t_unlocked.timestamp())
    with pytest.raises(Exception) as min_exc:
        await request_withdrawal(
            async_session,
            settings=settings,
            owner_type=OwnerType.TRADER,
            owner_id=trader.id,
            target_address="TRC20_TEST_WALLET_12345",
            amount_usdt=Decimal("10.000000"),
            totp_code=code_unlocked,
            now=t_unlocked,
        )
    assert getattr(min_exc.value, "code", None) == "WITHDRAWAL_POLICY_VIOLATION"

    w1 = await request_withdrawal(
        async_session,
        settings=settings,
        owner_type=OwnerType.TRADER,
        owner_id=trader.id,
        target_address="TRC20_TEST_WALLET_12345",
        amount_usdt=Decimal("60.000000"),
        totp_code=code_unlocked,
        now=t_unlocked,
    )
    t_second = t_unlocked + timedelta(minutes=10)
    code_second = compute_totp(secret, timestamp=t_second.timestamp())
    with pytest.raises(Exception) as cooldown_exc:
        await request_withdrawal(
            async_session,
            settings=settings,
            owner_type=OwnerType.TRADER,
            owner_id=trader.id,
            target_address="TRC20_TEST_WALLET_12345",
            amount_usdt=Decimal("60.000000"),
            totp_code=code_second,
            now=t_second,
        )
    assert getattr(cooldown_exc.value, "code", None) == "WITHDRAWAL_POLICY_VIOLATION"

    confirmed = await confirm_withdrawal(
        async_session, withdrawal_id=w1.id, tx_hash="0xabc123", now=t_unlocked
    )
    assert confirmed.status == "completed"

    await deposit_owner_usdt(
        async_session,
        owner_type=OwnerType.MERCHANT,
        owner_id=merchant.id,
        amount_usdt=Decimal("100.000000"),
        account_type=AccountType.MERCHANT_AVAILABLE,
        idempotency_key="dep-m-avail",
    )
    m_secret, _ = await setup_owner_totp(
        async_session, owner_type=OwnerType.MERCHANT, owner_id=merchant.id
    )
    m_code = compute_totp(m_secret, timestamp=t0.timestamp())
    await configure_whitelist_address(
        async_session,
        settings=settings,
        owner_type=OwnerType.MERCHANT,
        owner_id=merchant.id,
        address="TRC20_MERCHANT_99999",
        totp_code=m_code,
        now=t0,
    )
    m_code2 = compute_totp(m_secret, timestamp=t_unlocked.timestamp())
    w_m = await request_withdrawal(
        async_session,
        settings=settings,
        owner_type=OwnerType.MERCHANT,
        owner_id=merchant.id,
        target_address="TRC20_MERCHANT_99999",
        amount_usdt=Decimal("80.000000"),
        totp_code=m_code2,
        now=t_unlocked,
    )
    failed_w = await fail_withdrawal(
        async_session, withdrawal_id=w_m.id, reason="RPC node timeout"
    )
    assert failed_w.status == "failed"

    with TestClient(app) as client:
        client.post(
            "/v1/trader/banks",
            headers={"X-Trader-Key": "tk_w"},
            json={
                "bank_name": "Alfa",
                "account_label": "*5555",
                "daily_limit_rub": "50000.00",
            },
        )
        body = json.dumps(
            {
                "merchant_order_id": "m-disp-1",
                "amount_rub": "3000.00",
                "qr_payload": "https://qr.nspk.ru/AD1000DISP1?sum=300000",
                "webhook_url": "https://merchant.example.com/wh",
            }
        ).encode("utf-8")
        order_id = client.post(
            "/v1/orders/create",
            content=body,
            headers=_sign_headers(merchant.api_key, merchant.api_secret, body),
        ).json()["order_id"]

        client.post(
            f"/v1/trader/orders/{order_id}/accept", headers={"X-Trader-Key": "tk_w"}
        )
        order_row = sync_session.execute(
            select(Order).where(Order.id == UUID(order_id))
        ).scalar_one()
        order_row.status = OrderStatus.ON_HOLD.value
        sync_session.commit()

        sync_session.add(
            Dispute(
                order_id=order_row.id,
                opened_by=OwnerType.SYSTEM.value,
                reason="on_hold timeout",
            )
        )
        order_row.status = OrderStatus.DISPUTE.value
        sync_session.commit()

        msg_resp = client.post(
            f"/v1/trader/orders/{order_id}/dispute/messages",
            headers={"X-Trader-Key": "tk_w"},
            data={"message": "Attached bank screen"},
            files={"file": ("proof.png", b"PNGDATA", "image/png")},
        )
        assert msg_resp.status_code == 201
        assert msg_resp.json()["attachment_storage_key"] is not None

        # Trader reads dispute message history
        trader_msgs_resp = client.get(
            f"/v1/trader/orders/{order_id}/dispute/messages",
            headers={"X-Trader-Key": "tk_w"},
        )
        assert trader_msgs_resp.status_code == 200
        assert len(trader_msgs_resp.json()) == 1
        assert trader_msgs_resp.json()[0]["message"] == "Attached bank screen"

        # Merchant reads dispute message history
        merchant_msgs_resp = client.get(
            f"/v1/orders/{order_id}/dispute/messages",
            headers=_sign_headers(merchant.api_key, merchant.api_secret, b""),
        )
        assert merchant_msgs_resp.status_code == 200
        assert len(merchant_msgs_resp.json()) == 1
        assert merchant_msgs_resp.json()[0]["message"] == "Attached bank screen"

        sync_session.add(
            WebhookDelivery(
                order_id=order_row.id,
                event_id="evt-split-1",
                event_type="order.status_changed",
                status="dispute",
                webhook_url="https://merchant.example.com/wh",
                response_status_code=200,
                attempt=1,
                is_success=True,
            )
        )
        sync_session.commit()

        detail_resp = client.get(
            f"/v1/admin/disputes/{order_id}",
            headers={"X-Admin-Key": "adm_test_secret"},
        )
        assert detail_resp.status_code == 200
        assert len(detail_resp.json()["messages"]) == 1
        assert len(detail_resp.json()["webhook_deliveries"]) == 1
        assert detail_resp.json()["webhook_deliveries"][0]["event_id"] == "evt-split-1"
        assert detail_resp.json()["webhook_deliveries"][0]["is_success"] is True

        redeliver_resp = client.post(
            f"/v1/admin/orders/{order_id}/webhooks/redeliver",
            headers={"X-Admin-Key": "adm_test_secret"},
        )
        assert redeliver_resp.status_code == 200
        assert redeliver_resp.json()["redelivered"] is True

    resolved = await resolve_dispute(
        async_session,
        order_id=UUID(order_id),
        verdict=DisputeVerdict.RESOLVED_PENALTY,
        penalty_usdt=Decimal("25.000000"),
    )
    assert resolved.status == OrderStatus.PAID.value
    sync_session.refresh(trader)
    assert trader.is_banned is True
    assert trader.is_online is False
    _assert_ledger_zero_sum(sync_session)


def test_admin_maintenance_fee_rate_and_starter_tier_limits(
    mocker: MockerFixture,
) -> None:
    app, _async_session, sync_session, _redis, _settings, _webhooks, _telegram = (
        _create_test_env(mocker)
    )
    merchant = Merchant(
        id=uuid4(),
        name="Shop Limits",
        api_key="pk_lim",
        api_secret="sk_lim",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )
    trader = Trader(
        id=uuid4(),
        name="Trader Starter Limits",
        api_key="tk_lim",
        is_online=True,
    )
    sync_session.add_all([merchant, trader])
    sync_session.commit()

    admin_headers = {"X-Admin-Key": "adm_test_secret"}
    trader_headers = {"X-Trader-Key": "tk_lim"}

    with TestClient(app) as client:
        fee_resp = client.patch(
            f"/v1/admin/merchants/{merchant.id}/fee-rate",
            headers=admin_headers,
            json={"fee_rate": "0.025000"},
        )
        assert fee_resp.status_code == 200
        assert fee_resp.json()["fee_rate"] == "0.025000"

        client.post(
            f"/v1/admin/traders/{trader.id}/deposit",
            headers=admin_headers,
            json={
                "amount_usdt": "500.000000",
                "account_type": "trader_available",
                "idempotency_key": "dep-lim",
            },
        )
        client.post(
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
                "merchant_order_id": "m-big-1",
                "amount_rub": "20000.00",
                "qr_payload": "https://qr.nspk.ru/AD1000BIG1?sum=2000000",
                "webhook_url": "https://merchant.example.com/wh",
            }
        ).encode("utf-8")
        big_order_id = client.post(
            "/v1/orders/create",
            content=big_body,
            headers=_sign_headers(merchant.api_key, merchant.api_secret, big_body),
        ).json()["order_id"]

        accept_big = client.post(
            f"/v1/trader/orders/{big_order_id}/accept", headers=trader_headers
        )
        assert accept_big.status_code == 422
        assert accept_big.json()["error"]["code"] == "ORDER_AMOUNT_OUT_OF_LIMITS"

        maint_on = client.post(
            "/v1/admin/maintenance",
            headers=admin_headers,
            json={"enabled": True},
        )
        assert maint_on.status_code == 200
        assert maint_on.json()["maintenance_mode"] is True

        blocked_body = json.dumps(
            {
                "merchant_order_id": "m-maint-1",
                "amount_rub": "3000.00",
                "qr_payload": "https://qr.nspk.ru/AD1000MAINT1?sum=300000",
                "webhook_url": "https://merchant.example.com/wh",
            }
        ).encode("utf-8")
        blocked_resp = client.post(
            "/v1/orders/create",
            content=blocked_body,
            headers=_sign_headers(merchant.api_key, merchant.api_secret, blocked_body),
        )
        assert blocked_resp.status_code == 503
        assert blocked_resp.json()["error"]["code"] == "MAINTENANCE_MODE"

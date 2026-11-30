"""Shared pytest fixtures, database sessions, and factory helpers for API tests."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import fakeredis
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from p2p_api.api.deps import get_db_session, get_redis
from p2p_api.core.config import Settings
from p2p_api.db.base import Base
from p2p_api.db.models import (
    LedgerDirection,
    LedgerEntry,
    Order,
    OrderStatus,
    User,
    UserRole,
)
from p2p_api.main import create_app
from p2p_domain.security import compute_hmac_sha256, create_jwt_token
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

    async def scalar(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        return self._sync.scalar(statement, *args, **kwargs)


class _SessionFactoryAdapter:
    def __init__(self, async_session: _AsyncSessionAdapter) -> None:
        self._session = async_session

    def __call__(self) -> _SessionFactoryAdapter:
        return self

    async def __aenter__(self) -> _AsyncSessionAdapter:
        return self._session

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        pass


@dataclass
class TestDbSession:
    __test__ = False
    async_session: _AsyncSessionAdapter
    session_factory: _SessionFactoryAdapter
    sync_session: Session


@dataclass
class TestEnv:
    __test__ = False
    app: FastAPI
    client: TestClient
    async_session: _AsyncSessionAdapter
    sync_session: Session
    fake_redis: fakeredis.FakeAsyncRedis
    settings: Settings
    webhooks_sent: list[dict[str, Any]]
    telegram_alerts_sent: list[dict[str, Any]]
    admin_user: User | None = None
    admin_token: str = ""

    @property
    def admin_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.admin_token}"}


def make_fake_redis(mocker: MockerFixture) -> fakeredis.FakeAsyncRedis:
    """Create a FakeAsyncRedis instance with Lua lock-release emulated via pytest-mock."""
    fake_redis_instance = fakeredis.FakeAsyncRedis(decode_responses=True)

    async def _eval_release_lock(
        _script: str,
        _numkeys: int,
        key: str,
        token: str,
    ) -> int:
        if await fake_redis_instance.get(key) == token:
            return int(await fake_redis_instance.delete(key))
        return 0

    mocker.patch.object(fake_redis_instance, "eval", side_effect=_eval_release_lock)
    return fake_redis_instance


def make_valid_bank_pdf(*, amount_str: str = "5000.00", paid_at: datetime) -> bytes:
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


def sign_headers(api_key: str, api_secret: str, body: bytes) -> dict[str, str]:
    """Build signed HMAC-SHA256 headers matching Merchant Gateway contract."""
    return {
        "X-Api-Key": api_key,
        "X-Signature": compute_hmac_sha256(secret=api_secret, raw_body=body),
        "Content-Type": "application/json",
    }


def assert_ledger_zero_sum(sync_session: Session) -> None:
    """Assert double-entry zero-sum invariant across all committed ledger entries."""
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


def make_order(
    *,
    id: UUID | None = None,
    merchant_id: UUID,
    merchant_order_id: str,
    status: str = OrderStatus.CREATED.value,
    trader_id: UUID | None = None,
    amount_rub: Decimal = Decimal("1000.00"),
    amount_usdt: Decimal = Decimal("10.000000"),
    rate_locked: Decimal = Decimal("100.000000"),
    platform_fee_usdt: Decimal = Decimal("0.200000"),
    trader_spread_usdt: Decimal = Decimal("0.150000"),
    qr_payload: str = "https://qr.nspk.ru/test-order",
    qr_hash: str | None = None,
    webhook_url: str = "https://merchant.example/webhook",
    expires_at: datetime,
    qr_expires_at: datetime | None = None,
    receipt_buffer_until: datetime | None = None,
    on_hold_until: datetime | None = None,
) -> Order:
    """Factory creating fully-populated Order model instances."""
    return Order(
        id=id or uuid4(),
        merchant_id=merchant_id,
        merchant_order_id=merchant_order_id,
        trader_id=trader_id,
        status=status,
        amount_rub=amount_rub,
        amount_usdt=amount_usdt,
        rate_locked=rate_locked,
        platform_fee_usdt=platform_fee_usdt,
        trader_spread_usdt=trader_spread_usdt,
        qr_payload=qr_payload,
        qr_hash=qr_hash or str(uuid4().hex),
        webhook_url=webhook_url,
        expires_at=expires_at,
        qr_expires_at=qr_expires_at,
        receipt_buffer_until=receipt_buffer_until,
        on_hold_until=on_hold_until,
    )


@pytest.fixture
def test_db() -> TestDbSession:
    """Fixture providing isolated in-memory SQLite sync and async session adapters."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    sync_session = factory()
    async_session = _AsyncSessionAdapter(sync_session)
    session_factory = _SessionFactoryAdapter(async_session)
    return TestDbSession(
        async_session=async_session,
        session_factory=session_factory,
        sync_session=sync_session,
    )


@pytest.fixture
def fake_redis(mocker: MockerFixture) -> fakeredis.FakeAsyncRedis:
    """Fixture returning FakeAsyncRedis with Lua lock release."""
    return make_fake_redis(mocker)


@pytest.fixture
def test_env(mocker: MockerFixture) -> TestEnv:
    """Fixture providing full FastAPI test client environment with mocked I/O."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    sync_session = factory()
    async_session = _AsyncSessionAdapter(sync_session)
    redis_instance = make_fake_redis(mocker)

    settings = Settings(
        otel_enabled=False,
        default_exchange_rate=Decimal("90.000000"),
        default_platform_spread=Decimal("2.500000"),
    )
    admin_user = User(
        id=uuid4(),
        telegram_username="admin",
        role=UserRole.ADMIN.value,
        is_banned=False,
    )
    sync_session.add(admin_user)
    sync_session.commit()
    admin_token = create_jwt_token(
        {"sub": str(admin_user.id), "role": UserRole.ADMIN.value, "type": "access"},
        settings.jwt_secret_key,
    )
    app = create_app(settings)

    async def _override_session() -> AsyncIterator[_AsyncSessionAdapter]:
        yield async_session

    async def _override_redis() -> fakeredis.FakeAsyncRedis:
        return redis_instance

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

    client = TestClient(app)
    return TestEnv(
        app=app,
        client=client,
        async_session=async_session,
        sync_session=sync_session,
        fake_redis=redis_instance,
        settings=settings,
        webhooks_sent=webhooks_sent,
        telegram_alerts_sent=telegram_alerts_sent,
        admin_user=admin_user,
        admin_token=admin_token,
    )

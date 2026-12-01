"""Tests for production hardening: Client IP/UA middleware, security headers, rate limiting, and ledger watchdog."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import fakeredis
import pytest
from fastapi.testclient import TestClient
from p2p_api.core.config import Settings
from p2p_api.core.rate_limit import RateLimiter
from p2p_api.db.redis import is_circuit_breaker_active, set_circuit_breaker
from p2p_api.main import create_app
from p2p_api.tasks.maintenance import audit_ledger_invariants
from p2p_domain.exceptions import RateLimitExceededError
from pytest_mock import MockerFixture


def test_client_ip_and_user_agent_context_middleware() -> None:
    """Request context middleware extracts IP from X-Forwarded-For and User-Agent."""
    app = create_app(Settings(otel_enabled=False))

    with TestClient(app) as client:
        resp = client.get(
            "/health/live",
            headers={
                "X-Forwarded-For": "203.0.113.195, 70.41.3.18",
                "User-Agent": "Antigravity-Client/1.0",
                "X-Trace-Id": "test-trace-id-12345",
            },
        )
        assert resp.status_code == 200
        assert resp.headers.get("X-Trace-Id") == "test-trace-id-12345"


def test_cors_and_security_headers_middleware() -> None:
    """Security headers (nosniff, DENY, CSP) and CORS headers are attached."""
    app = create_app(
        Settings(
            otel_enabled=False,
            cors_allowed_origins=["http://localhost:3000"],
            environment="production",
            debug=False,
        )
    )

    with TestClient(app) as client:
        resp = client.get(
            "/health/live",
            headers={"Origin": "http://localhost:3000"},
        )
        assert resp.status_code == 200
        assert resp.headers.get("X-Content-Type-Options") == "nosniff"
        assert resp.headers.get("X-Frame-Options") == "DENY"
        assert "Content-Security-Policy" in resp.headers
        assert (
            resp.headers.get("Access-Control-Allow-Origin") == "http://localhost:3000"
        )
        assert "Strict-Transport-Security" in resp.headers


@pytest.mark.anyio
async def test_redis_sliding_window_rate_limiter() -> None:
    """Sliding-window rate limiter allows within threshold and raises RateLimitExceededError upon breach."""
    fake_redis = fakeredis.FakeAsyncRedis(decode_responses=True)
    limiter = RateLimiter(
        fake_redis,
        action="test_action",
        max_requests=3,
        window_seconds=60,
    )

    await limiter.check("client-ip-1")
    await limiter.check("client-ip-1")
    await limiter.check("client-ip-1")

    with pytest.raises(RateLimitExceededError) as exc_info:
        await limiter.check("client-ip-1")
    assert "Too many requests for test_action" in str(exc_info.value)

    await limiter.check("client-ip-2")


@pytest.mark.anyio
async def test_circuit_breaker_redis_flag() -> None:
    """Circuit breaker flag can be set and queried in Redis."""
    fake_redis = fakeredis.FakeAsyncRedis(decode_responses=True)
    assert await is_circuit_breaker_active(fake_redis) is False

    await set_circuit_breaker(fake_redis, active=True)
    assert await is_circuit_breaker_active(fake_redis) is True

    await set_circuit_breaker(fake_redis, active=False)
    assert await is_circuit_breaker_active(fake_redis) is False


@pytest.mark.anyio
async def test_audit_ledger_invariants_balanced(mocker: MockerFixture) -> None:
    """Ledger audit passes when SUM(debit) == SUM(credit) and account balances match deltas."""
    fake_redis = fakeredis.FakeAsyncRedis(decode_responses=True)
    mock_session = mocker.MagicMock()
    mock_session.commit = AsyncMock()
    mock_session.refresh = AsyncMock()

    mock_global_res = mocker.MagicMock()
    mock_global_res.one.return_value = (Decimal("100.000000"), Decimal("100.000000"))

    mock_parity_res = mocker.MagicMock()
    mock_parity_res.all.return_value = []

    mock_session.execute = AsyncMock(side_effect=[mock_global_res, mock_parity_res])

    summary = await audit_ledger_invariants(mock_session, redis_client=fake_redis)
    assert summary["healthy"] is True
    assert summary["circuit_breaker_active"] is False
    assert await is_circuit_breaker_active(fake_redis) is False


@pytest.mark.anyio
async def test_audit_ledger_invariants_unbalanced_triggers_circuit_breaker(
    mocker: MockerFixture,
) -> None:
    """Ledger audit triggers Circuit Breaker when SUM(debit) != SUM(credit)."""
    fake_redis = fakeredis.FakeAsyncRedis(decode_responses=True)
    mock_session = mocker.MagicMock()
    mock_session.commit = AsyncMock()
    mock_session.refresh = AsyncMock()

    mock_global_res = mocker.MagicMock()
    mock_global_res.one.return_value = (Decimal("100.000000"), Decimal("95.000000"))

    mock_parity_res = mocker.MagicMock()
    mock_parity_res.all.return_value = []

    mock_session.execute = AsyncMock(side_effect=[mock_global_res, mock_parity_res])

    summary = await audit_ledger_invariants(mock_session, redis_client=fake_redis)
    assert summary["healthy"] is False
    assert summary["circuit_breaker_active"] is True
    assert await is_circuit_breaker_active(fake_redis) is True


@pytest.mark.anyio
async def test_trader_auto_suspension_on_excessive_open_disputes(
    mocker: MockerFixture,
) -> None:
    """Trader with 3 or more active unresolved disputes is blocked from accepting orders."""
    from p2p_api.services.trader import accept_order_by_trader
    from p2p_domain.exceptions import InvalidOrderStateError

    mock_session = mocker.MagicMock()
    mock_session.commit = AsyncMock()
    mock_session.refresh = AsyncMock()

    mock_order = mocker.MagicMock()
    mock_order.status = "created"
    mock_order.amount_rub = Decimal("5000.00")
    mock_order.amount_usdt = Decimal("55.000000")
    mock_order.expires_at = datetime.now(UTC) + timedelta(minutes=10)

    mock_trader = mocker.MagicMock()
    mock_trader.id = uuid4()
    mock_trader.is_banned = False
    mock_trader.is_online = True

    res_order = mocker.MagicMock()
    res_order.scalar_one_or_none.return_value = mock_order

    res_trader = mocker.MagicMock()
    res_trader.scalar_one.return_value = mock_trader

    res_disputes = mocker.MagicMock()
    res_disputes.scalar_one.return_value = 3

    mock_session.execute = AsyncMock(side_effect=[res_order, res_trader, res_disputes])

    settings = Settings(
        starter_min_order_rub=Decimal("1000.00"),
        starter_max_order_rub=Decimal("15000.00"),
    )

    with pytest.raises(InvalidOrderStateError) as exc_info:
        await accept_order_by_trader(
            mock_session,
            redis_client=None,
            settings=settings,
            order_id=uuid4(),
            trader=mock_trader,
        )

    assert "excessive active disputes" in str(exc_info.value)
    assert mock_trader.is_online is False


def test_receipt_content_hash_and_expiration_window() -> None:
    """PDF verification extracts content hash and validates payment time within order window."""
    from p2p_domain.pdf_receipt import verify_pdf_receipt

    def _build_minimal_pdf(*, producer: str, creator: str, text_line: str) -> bytes:
        stream_body = f"BT /F1 12 Tf 72 720 Td ({text_line}) Tj ET"
        objects = [
            "1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
            "2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
            "3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            "/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
            "4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
            f"5 0 obj << /Length {len(stream_body.encode('latin-1'))} >>\n"
            f"stream\n{stream_body}\nendstream\nendobj\n",
            f"6 0 obj << /Producer ({producer}) /Creator ({creator}) >> endobj\n",
        ]
        header = b"%PDF-1.4\n"
        offsets: list[int] = []
        body = bytearray(header)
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

    now = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)
    accepted_at = now
    expires_at = now + timedelta(minutes=15)

    valid_pdf = _build_minimal_pdf(
        producer="Sberbank OpenPDF Generator",
        creator="Sberbank",
        text_line="amount: 5000.00 RUB 01.12.2026 12:05:00 operation id: OP123456",
    )

    res = verify_pdf_receipt(
        pdf_bytes=valid_pdf,
        mime_type="application/pdf",
        expected_amount_rub=Decimal("5000.00"),
        order_accepted_at=accepted_at,
        order_expires_at=expires_at,
    )
    assert res.verified is True
    assert res.content_hash is not None
    assert len(res.content_hash) == 64

    late_pdf = _build_minimal_pdf(
        producer="Sberbank OpenPDF Generator",
        creator="Sberbank",
        text_line="amount: 5000.00 RUB 01.12.2026 12:35:00",
    )
    late_res = verify_pdf_receipt(
        pdf_bytes=late_pdf,
        mime_type="application/pdf",
        expected_amount_rub=Decimal("5000.00"),
        order_accepted_at=accepted_at,
        order_expires_at=expires_at,
    )
    assert late_res.verified is False
    assert "exceeds order expiration window" in str(late_res.failure_reason)


@pytest.mark.anyio
async def test_receipt_duplicate_detection_rejects_resubmission(
    mocker: MockerFixture,
) -> None:
    """Submitting a receipt whose content hash was already verified for another order is rejected."""
    from p2p_api.services.trader import submit_receipt_pdf
    from p2p_domain.enums import OrderStatus, ReceiptVerificationStatus

    mock_session = mocker.MagicMock()
    mock_session.commit = AsyncMock()
    mock_session.refresh = AsyncMock()

    order_id_1 = uuid4()
    order_id_2 = uuid4()
    now = datetime.now(UTC)

    mock_order = mocker.MagicMock()
    mock_order.id = order_id_2
    mock_order.status = OrderStatus.PROCESSING.value
    mock_order.accepted_at = now - timedelta(minutes=2)
    mock_order.expires_at = now + timedelta(minutes=10)
    mock_order.amount_rub = Decimal("3000.00")
    mock_order.amount_usdt = Decimal("33.000000")
    mock_order.merchant_id = None
    mock_order.user_id = uuid4()

    res_order = mocker.MagicMock()
    res_order.scalar_one_or_none.return_value = mock_order

    res_dup = mocker.MagicMock()
    res_dup.scalar_one_or_none.return_value = order_id_1

    mock_session.execute = AsyncMock(side_effect=[res_order, res_dup])

    mocker.patch(
        "p2p_api.services.trader.verify_pdf_receipt",
        return_value=mocker.MagicMock(
            verified=True,
            pdf_producer="Sberbank",
            pdf_creator="Sberbank",
            parsed_amount_rub=Decimal("3000.00"),
            parsed_paid_at=now,
            content_hash="dup-hash-12345",
            raw_sha256="raw-hash-12345",
            operation_id="OP999",
            failure_reason=None,
        ),
    )
    mocker.patch(
        "p2p_api.services.trader.S3ReceiptStorage.upload_receipt_pdf",
        new=AsyncMock(return_value="receipts/order2.pdf"),
    )
    mocker.patch(
        "p2p_api.services.trader.notify_trader_order_status",
        new=AsyncMock(),
    )

    settings = Settings()
    order, receipt = await submit_receipt_pdf(
        mock_session,
        redis_client=None,
        settings=settings,
        trader_id=uuid4(),
        order_id=order_id_2,
        pdf_bytes=b"%PDF-1.4 dummy",
        mime_type="application/pdf",
    )

    assert receipt.verification_status == ReceiptVerificationStatus.FAILED.value
    assert "Duplicate receipt detected" in str(receipt.failure_reason)

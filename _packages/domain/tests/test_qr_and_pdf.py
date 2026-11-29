"""Unit tests for NSPK/GOST QR parsing and PDF receipt verification."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from p2p_domain.exceptions import (
    QrAmountMismatchError,
    QrInvalidFormatError,
    QrTtlTooLowError,
)
from p2p_domain.pdf_receipt import verify_pdf_receipt
from p2p_domain.qr import (
    decode_qr_image_bytes,
    generate_qr_png_bytes,
    parse_and_validate_qr,
)


def _build_minimal_pdf(*, producer: str, creator: str, text_line: str) -> bytes:
    """Construct a valid single-page PDF byte payload with metadata and Helvetica text."""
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


def test_nspk_qr_normalization_and_hash_stability() -> None:
    qr1 = parse_and_validate_qr(
        "https://qr.nspk.ru/AD1000123456?type=02&bank=100000000111&sum=500000&cur=RUB&ttl=300",
        expected_amount_rub=Decimal("5000.00"),
    )
    qr2 = parse_and_validate_qr(
        "  https://qr.nspk.ru/AD1000123456/?cur=RUB&sum=500000&ttl=300&bank=100000000111&type=02 ",
        expected_amount_rub=Decimal("5000.00"),
    )

    assert qr1.qr_hash == qr2.qr_hash
    assert len(qr1.qr_hash) == 64
    assert qr1.amount_rub == Decimal("5000.00")


def test_gost_qr_parsing_validates_sum() -> None:
    gost_qr = (
        "ST00012|Name=OOO Merchant|PersonalAcc=40702810000000000001|"
        "BankName=SBER|BIC=044525225|CorrespAcc=30101810400000000225|Sum=150050"
    )
    parsed = parse_and_validate_qr(
        gost_qr,
        expected_amount_rub=Decimal("1500.50"),
    )
    assert parsed.amount_rub == Decimal("1500.50")


def test_qr_rejects_invalid_format_amount_mismatch_and_low_ttl() -> None:
    with pytest.raises(QrInvalidFormatError):
        parse_and_validate_qr(
            "https://evil.example.com/pay?sum=500000",
            expected_amount_rub=Decimal("5000.00"),
        )

    with pytest.raises(QrAmountMismatchError):
        parse_and_validate_qr(
            "https://qr.nspk.ru/AD1000123456?sum=499900",
            expected_amount_rub=Decimal("5000.00"),
        )

    with pytest.raises(QrTtlTooLowError):
        parse_and_validate_qr(
            "https://qr.nspk.ru/AD1000123456?sum=500000&ttl=90",
            expected_amount_rub=Decimal("5000.00"),
            min_remaining_ttl_seconds=120,
        )


def test_pdf_receipt_verification_success_and_editor_rejection() -> None:
    accepted_at = datetime(2026, 11, 28, 0, 10, 0, tzinfo=UTC)
    valid_pdf = _build_minimal_pdf(
        producer="Tinkoff Bank Receipt Service",
        creator="T-Bank Core",
        text_line="Amount: 5000.00 28.11.2026 00:12:30",
    )

    ok_res = verify_pdf_receipt(
        pdf_bytes=valid_pdf,
        mime_type="application/pdf",
        expected_amount_rub=Decimal("5000.00"),
        order_accepted_at=accepted_at,
    )
    assert ok_res.verified is True
    assert ok_res.parsed_amount_rub == Decimal("5000.00")

    forged_pdf = _build_minimal_pdf(
        producer="Adobe Photoshop 2026",
        creator="Photoshop",
        text_line="Amount: 5000.00 28.11.2026 00:12:30",
    )
    forged_res = verify_pdf_receipt(
        pdf_bytes=forged_pdf,
        mime_type="application/pdf",
        expected_amount_rub=Decimal("5000.00"),
        order_accepted_at=accepted_at,
    )
    assert forged_res.verified is False
    assert forged_res.failure_reason is not None

    early_pdf = _build_minimal_pdf(
        producer="Sberbank OpenPDF",
        creator="Sberbank",
        text_line="Amount: 5000.00 28.11.2026 00:05:00",
    )
    early_res = verify_pdf_receipt(
        pdf_bytes=early_pdf,
        mime_type="application/pdf",
        expected_amount_rub=Decimal("5000.00"),
        order_accepted_at=accepted_at,
    )
    assert early_res.verified is False


def test_qr_code_image_generation_and_detection() -> None:
    """Verify PNG QR image generation via qrcode and payload decoding via OpenCV."""
    payload = "https://qr.nspk.ru/AD1000VALIDTEST?sum=500000"
    qr_png = generate_qr_png_bytes(payload)
    assert len(qr_png) > 100
    assert qr_png[:8] == b"\x89PNG\r\n\x1a\n"

    decoded = decode_qr_image_bytes(qr_png)
    assert decoded == payload

    empty_decoded = decode_qr_image_bytes(b"not an image")
    assert empty_decoded is None

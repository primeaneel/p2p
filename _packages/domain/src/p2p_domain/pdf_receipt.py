"""PDF receipt auto-verification against bank generator whitelist, amount, and time."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from pypdf import PdfReader

from p2p_domain.finance import quantize_rub

BLACKLISTED_EDITORS = (
    "photoshop",
    "illustrator",
    "canva",
    "gimp",
    "coreldraw",
    "figma",
    "inkscape",
)

WHITELISTED_GENERATORS = (
    "sberbank",
    "tinkoff",
    "t-bank",
    "alfa-bank",
    "alfabank",
    "vtb",
    "raiffeisen",
    "gazprombank",
    "ozon",
    "yandex",
    "openpdf",
    "itext",
    "jasperreports",
    "apache fop",
    "reportlab",
    "pdfbox",
)

_AMOUNT_RE = re.compile(
    r"(?:сумма|итого|amount|платеж)[:\s]*([0-9][0-9\s\u00a0]*[.,][0-9]{2}|[0-9][0-9\s\u00a0]+)",
    re.IGNORECASE,
)
_DATETIME_RE = re.compile(
    r"(\d{2}\.\d{2}\.\d{4}\s+\d{2}:\d{2}(?::\d{2})?|\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2})"
)


@dataclass(frozen=True, slots=True)
class ReceiptVerificationResult:
    """Outcome of automated PDF receipt inspection."""

    verified: bool
    pdf_producer: str | None
    pdf_creator: str | None
    parsed_amount_rub: Decimal | None
    parsed_paid_at: datetime | None
    failure_reason: str | None = None


def _parse_amount_from_text(text: str) -> Decimal | None:
    """Extract and parse RUB amount from extracted PDF text using regex."""
    match = _AMOUNT_RE.search(text)
    if not match:
        return None
    raw_num = (
        match.group(1).replace(" ", "").replace("\u00a0", "").replace(",", ".").strip()
    )
    try:
        return quantize_rub(Decimal(raw_num))
    except InvalidOperation:
        return None


def _parse_datetime_from_text(text: str) -> datetime | None:
    """Extract and parse payment timestamp from extracted PDF text."""
    match = _DATETIME_RE.search(text)
    if not match:
        return None
    raw_dt = match.group(1).strip()
    for fmt in (
        "%d.%m.%Y %H:%M:%S",
        "%d.%m.%Y %H:%M",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
    ):
        try:
            return datetime.strptime(raw_dt, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def verify_pdf_receipt(
    *,
    pdf_bytes: bytes,
    mime_type: str,
    expected_amount_rub: Decimal,
    order_accepted_at: datetime,
) -> ReceiptVerificationResult:
    """Verify PDF metadata and parsed payment attributes without throwing on failure."""
    if mime_type.lower() != "application/pdf":
        return ReceiptVerificationResult(
            verified=False,
            pdf_producer=None,
            pdf_creator=None,
            parsed_amount_rub=None,
            parsed_paid_at=None,
            failure_reason="Only application/pdf MIME type is allowed",
        )

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
    except Exception as exc:
        return ReceiptVerificationResult(
            verified=False,
            pdf_producer=None,
            pdf_creator=None,
            parsed_amount_rub=None,
            parsed_paid_at=None,
            failure_reason=f"Unreadable PDF document: {exc}",
        )

    metadata = reader.metadata or {}
    producer = str(metadata.get("/Producer", "") or "").strip() or None
    creator = str(metadata.get("/Creator", "") or "").strip() or None
    combined_meta = f"{producer or ''} {creator or ''}".lower()

    if any(editor in combined_meta for editor in BLACKLISTED_EDITORS):
        return ReceiptVerificationResult(
            verified=False,
            pdf_producer=producer,
            pdf_creator=creator,
            parsed_amount_rub=None,
            parsed_paid_at=None,
            failure_reason="PDF generated or modified by disallowed graphic editor",
        )

    if not any(allowed in combined_meta for allowed in WHITELISTED_GENERATORS):
        return ReceiptVerificationResult(
            verified=False,
            pdf_producer=producer,
            pdf_creator=creator,
            parsed_amount_rub=None,
            parsed_paid_at=None,
            failure_reason="PDF generator is not in trusted bank whitelist",
        )

    extracted_text = "\n".join((page.extract_text() or "") for page in reader.pages)
    parsed_amount = _parse_amount_from_text(extracted_text)
    parsed_paid_at = _parse_datetime_from_text(extracted_text)

    if parsed_amount is None or parsed_amount != quantize_rub(expected_amount_rub):
        return ReceiptVerificationResult(
            verified=False,
            pdf_producer=producer,
            pdf_creator=creator,
            parsed_amount_rub=parsed_amount,
            parsed_paid_at=parsed_paid_at,
            failure_reason="Parsed PDF amount is missing or mismatches order amount",
        )

    accepted_utc = (
        order_accepted_at
        if order_accepted_at.tzinfo is not None
        else order_accepted_at.replace(tzinfo=UTC)
    )
    if parsed_paid_at is None or parsed_paid_at <= accepted_utc:
        return ReceiptVerificationResult(
            verified=False,
            pdf_producer=producer,
            pdf_creator=creator,
            parsed_amount_rub=parsed_amount,
            parsed_paid_at=parsed_paid_at,
            failure_reason="Parsed receipt timestamp must be strictly after order.accepted_at",
        )

    return ReceiptVerificationResult(
        verified=True,
        pdf_producer=producer,
        pdf_creator=creator,
        parsed_amount_rub=parsed_amount,
        parsed_paid_at=parsed_paid_at,
        failure_reason=None,
    )

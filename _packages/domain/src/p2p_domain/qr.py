"""QR code parser, normalizer, and validator for NSPK SBP and GOST R 56042-2014."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from p2p_domain.exceptions import (
    QrAmountMismatchError,
    QrInvalidFormatError,
    QrTtlTooLowError,
)
from p2p_domain.finance import quantize_rub

_GOST_HEADER_RE = re.compile(r"^ST0001[12]\|", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ParsedQr:
    """Validated and normalized QR payload with deterministic SHA-256 hash."""

    normalized_payload: str
    qr_hash: str
    amount_rub: Decimal
    qr_expires_at: datetime | None
    merchant_name: str | None = None
    account_number: str | None = None
    bank_name: str | None = None
    payment_purpose: str | None = None


def _parse_kopecks_to_rub(raw_sum: str) -> Decimal:
    """Parse kopecks string value and convert to quantized RUB Decimal."""
    try:
        kopecks = Decimal(raw_sum.strip())
    except InvalidOperation as exc:
        raise QrInvalidFormatError("QR Sum parameter is not numeric") from exc
    if kopecks <= Decimal("0"):
        raise QrAmountMismatchError("QR Sum must be positive")
    return quantize_rub(kopecks / Decimal("100"))


def _parse_ttl_timestamp(
    *,
    ttl_value: str | None,
    exp_value: str | None,
    now: datetime,
    min_remaining_ttl_seconds: int,
) -> datetime | None:
    """Parse QR expiration timestamp and validate minimum remaining lifetime."""
    if ttl_value is not None:
        try:
            ttl_seconds = int(ttl_value.strip())
        except ValueError as exc:
            raise QrInvalidFormatError("QR ttl parameter is invalid") from exc
        if ttl_seconds < min_remaining_ttl_seconds:
            raise QrTtlTooLowError(
                f"Remaining dynamic QR TTL ({ttl_seconds}s) is below {min_remaining_ttl_seconds}s"
            )
        return now + timedelta(seconds=ttl_seconds)

    if exp_value is not None:
        raw_exp = exp_value.strip()
        try:
            if raw_exp.isdigit():
                expires_at = datetime.fromtimestamp(int(raw_exp), tz=UTC)
            else:
                parsed = datetime.fromisoformat(raw_exp.replace("Z", "+00:00"))
                expires_at = parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        except ValueError as exc:
            raise QrInvalidFormatError("QR exp parameter is invalid") from exc

        remaining = (expires_at - now).total_seconds()
        if remaining < min_remaining_ttl_seconds:
            raise QrTtlTooLowError(
                f"Remaining dynamic QR TTL ({int(remaining)}s) is below {min_remaining_ttl_seconds}s"
            )
        return expires_at

    return None


def _parse_nspk_url(
    raw_qr: str,
    *,
    expected_amount_rub: Decimal | None = None,
    min_remaining_ttl_seconds: int,
    now: datetime,
) -> ParsedQr:
    """Validate NSPK URL format, compare amount, check TTL, and calculate payload hash."""
    parsed = urlparse(raw_qr)
    if parsed.scheme.lower() != "https" or parsed.netloc.lower() != "qr.nspk.ru":
        raise QrInvalidFormatError("NSPK QR must start with https://qr.nspk.ru/")
    if not parsed.path or parsed.path == "/":
        raise QrInvalidFormatError("NSPK QR path is missing")

    query_items = parse_qsl(parsed.query, keep_blank_values=False)
    params = {k.lower(): v for k, v in query_items}

    raw_sum = params.get("sum")
    if raw_sum is None:
        raise QrAmountMismatchError("NSPK QR payload does not contain sum parameter")
    qr_amount_rub = _parse_kopecks_to_rub(raw_sum)
    if expected_amount_rub is not None and qr_amount_rub != quantize_rub(
        expected_amount_rub
    ):
        raise QrAmountMismatchError(
            f"QR amount {qr_amount_rub} does not match expected {quantize_rub(expected_amount_rub)}"
        )

    qr_expires_at = _parse_ttl_timestamp(
        ttl_value=params.get("ttl"),
        exp_value=params.get("exp") or params.get("expires_at"),
        now=now,
        min_remaining_ttl_seconds=min_remaining_ttl_seconds,
    )

    normalized_query = urlencode(sorted((k.lower(), v) for k, v in query_items))
    normalized = urlunparse(
        ("https", "qr.nspk.ru", parsed.path.rstrip("/"), "", normalized_query, "")
    )
    qr_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    bank_id = params.get("bank")
    return ParsedQr(
        normalized_payload=normalized,
        qr_hash=qr_hash,
        amount_rub=qr_amount_rub,
        qr_expires_at=qr_expires_at,
        bank_name=f"Bank {bank_id}" if bank_id else None,
    )


def _parse_gost_qr(
    raw_qr: str,
    *,
    expected_amount_rub: Decimal | None = None,
    min_remaining_ttl_seconds: int,
    now: datetime,
) -> ParsedQr:
    """Validate GOST R 56042-2014 QR format, compare amount, and calculate payload hash."""
    segments = [seg for seg in raw_qr.split("|") if seg]
    if len(segments) < 2:
        raise QrInvalidFormatError("GOST R 56042-2014 QR has insufficient fields")

    header = segments[0].upper()
    kv_pairs: list[tuple[str, str]] = []
    fields_lower: dict[str, str] = {}
    for seg in segments[1:]:
        if "=" not in seg:
            raise QrInvalidFormatError("Malformed GOST QR key=value field")
        key, value = seg.split("=", 1)
        key_clean = key.strip()
        value_clean = value.strip()
        kv_pairs.append((key_clean, value_clean))
        fields_lower[key_clean.lower()] = value_clean

    raw_sum = fields_lower.get("sum")
    if raw_sum is None:
        raise QrAmountMismatchError("GOST QR payload does not contain Sum field")
    qr_amount_rub = _parse_kopecks_to_rub(raw_sum)
    if expected_amount_rub is not None and qr_amount_rub != quantize_rub(
        expected_amount_rub
    ):
        raise QrAmountMismatchError(
            f"QR amount {qr_amount_rub} does not match expected {quantize_rub(expected_amount_rub)}"
        )

    qr_expires_at = _parse_ttl_timestamp(
        ttl_value=fields_lower.get("ttl"),
        exp_value=fields_lower.get("exp"),
        now=now,
        min_remaining_ttl_seconds=min_remaining_ttl_seconds,
    )

    normalized = "|".join([header, *(f"{k}={v}" for k, v in kv_pairs)])
    qr_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    return ParsedQr(
        normalized_payload=normalized,
        qr_hash=qr_hash,
        amount_rub=qr_amount_rub,
        qr_expires_at=qr_expires_at,
        merchant_name=fields_lower.get("name"),
        account_number=fields_lower.get("personalacc"),
        bank_name=fields_lower.get("bankname"),
        payment_purpose=fields_lower.get("purpose"),
    )


def parse_and_validate_qr(
    qr_payload: str,
    *,
    expected_amount_rub: Decimal | None = None,
    min_remaining_ttl_seconds: int = 120,
    now: datetime | None = None,
) -> ParsedQr:
    """Validate NSPK or GOST R 56042-2014 QR payload and return normalized hash."""
    raw = qr_payload.strip()
    if not raw:
        raise QrInvalidFormatError("QR payload cannot be empty")

    current_time = now or datetime.now(UTC)

    if raw.lower().startswith("https://qr.nspk.ru/"):
        return _parse_nspk_url(
            raw,
            expected_amount_rub=expected_amount_rub,
            min_remaining_ttl_seconds=min_remaining_ttl_seconds,
            now=current_time,
        )

    if _GOST_HEADER_RE.match(raw):
        return _parse_gost_qr(
            raw,
            expected_amount_rub=expected_amount_rub,
            min_remaining_ttl_seconds=min_remaining_ttl_seconds,
            now=current_time,
        )

    raise QrInvalidFormatError(
        "QR must start with https://qr.nspk.ru/ or follow GOST R 56042-2014 (ST00012)"
    )


def generate_qr_png_bytes(payload: str, box_size: int = 10, border: int = 2) -> bytes:
    """Generate high-contrast PNG image bytes for QR payload using qrcode."""
    import io

    import qrcode

    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=box_size,
        border=border,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return buffer.getvalue()


def decode_qr_image_bytes(image_bytes: bytes) -> str | None:
    """Decode and extract QR payload text from image bytes using OpenCV detector."""
    import cv2
    import numpy as np

    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        return None
    val, _, _ = cv2.QRCodeDetector().detectAndDecode(img)
    return str(val) if val else None

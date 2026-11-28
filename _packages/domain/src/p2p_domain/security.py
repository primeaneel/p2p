"""Cryptographic helpers for Merchant API HMAC-SHA256 authentication, webhooks, and 2FA TOTP."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time


def compute_hmac_sha256(secret: str, raw_body: bytes) -> str:
    """Compute lowercase hex HMAC-SHA256 signature of raw request bytes."""
    return hmac.new(
        key=secret.encode("utf-8"),
        msg=raw_body,
        digestmod=hashlib.sha256,
    ).hexdigest()


def verify_hmac_signature(
    secret: str,
    raw_body: bytes,
    provided_signature: str,
) -> bool:
    """Constant-time verification of HMAC-SHA256 hex signature."""
    if not provided_signature:
        return False
    expected = compute_hmac_sha256(secret=secret, raw_body=raw_body)
    return hmac.compare_digest(expected, provided_signature.strip().lower())


def mask_api_key(api_key: str) -> str:
    """Return masked prefix of an API key safe for logging and audit records."""
    if len(api_key) <= 6:
        return "***"
    return f"{api_key[:4]}...{api_key[-2:]}"


def generate_api_key(prefix: str = "pk") -> str:
    """Generate a high-entropy public API key token."""
    return f"{prefix}_{secrets.token_hex(16)}"


def generate_api_secret() -> str:
    """Generate a cryptographic secret key for HMAC authentication."""
    return f"sk_{secrets.token_urlsafe(32)}"


def generate_totp_secret(num_bytes: int = 20) -> str:
    """Generate a Base32-encoded TOTP secret compatible with RFC 6238."""
    return base64.b32encode(secrets.token_bytes(num_bytes)).decode("ascii").rstrip("=")


def compute_totp(
    secret: str,
    *,
    timestamp: float | None = None,
    step_seconds: int = 30,
    digits: int = 6,
) -> str:
    """Compute RFC 6238 TOTP code for a Base32 secret at a given UNIX timestamp."""
    normalized = secret.strip().upper().replace(" ", "")
    padding = "=" * ((8 - len(normalized) % 8) % 8)
    key = base64.b32decode(normalized + padding, casefold=True)
    counter = int((time.time() if timestamp is None else timestamp) // step_seconds)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (
        10**digits
    )
    return f"{code_int:0{digits}d}"


def verify_totp(
    secret: str | None,
    code: str | None,
    *,
    timestamp: float | None = None,
    step_seconds: int = 30,
    window: int = 1,
) -> bool:
    """Verify a 6-digit RFC 6238 TOTP code with constant-time comparison."""
    if not secret or not code:
        return False
    cleaned = code.strip()
    if len(cleaned) != 6 or not cleaned.isdigit():
        return False

    now_ts = time.time() if timestamp is None else timestamp
    try:
        for delta in range(-window, window + 1):
            candidate = compute_totp(
                secret,
                timestamp=now_ts + (delta * step_seconds),
                step_seconds=step_seconds,
            )
            if hmac.compare_digest(candidate, cleaned):
                return True
    except Exception:
        return False
    return False

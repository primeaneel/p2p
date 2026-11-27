"""Cryptographic helpers for Merchant API HMAC-SHA256 authentication and webhooks."""

from __future__ import annotations

import hashlib
import hmac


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

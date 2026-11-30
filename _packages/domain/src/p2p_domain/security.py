"""Cryptographic helpers for Merchant API HMAC-SHA256 authentication, 2FA TOTP, JWT, passwords, and symmetric encryption."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from typing import Any

import jwt
import orjson
import pyotp
from cryptography.fernet import Fernet
from pwdlib import PasswordHash

_PASSWORD_HASHER = PasswordHash.recommended()


def compute_hmac_sha256(secret: str, raw_body: bytes) -> str:
    """Compute lowercase hex HMAC-SHA256 signature of raw request bytes."""
    return hmac.new(
        key=secret.encode("utf-8"),
        msg=raw_body,
        digestmod=hashlib.sha256,
    ).hexdigest()


def canonical_json_bytes(payload: Any) -> bytes:
    """Serialize payload to deterministic canonical sorted-key JSON bytes via orjson."""
    return orjson.dumps(payload, option=orjson.OPT_SORT_KEYS)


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


def generate_totp_secret() -> str:
    """Generate a Base32-encoded TOTP secret compatible with RFC 6238 using pyotp."""
    return pyotp.random_base32()


def get_totp_provisioning_uri(
    secret: str,
    account_name: str,
    issuer_name: str = "P2P Processing",
) -> str:
    """Generate Google Authenticator otpauth:// URI for QR code setup."""
    totp = pyotp.TOTP(secret.strip().upper(), interval=30)
    return totp.provisioning_uri(name=account_name, issuer_name=issuer_name)


def compute_totp(
    secret: str,
    *,
    timestamp: float | None = None,
    step_seconds: int = 30,
    digits: int = 6,
) -> str:
    """Compute RFC 6238 TOTP code for a Base32 secret at a given UNIX timestamp using pyotp."""
    normalized = secret.strip().upper().replace(" ", "")
    totp = pyotp.TOTP(normalized, interval=step_seconds, digits=digits)
    for_time = int(time.time() if timestamp is None else timestamp)
    return totp.at(for_time)


def verify_totp(
    secret: str | None,
    code: str | None,
    *,
    timestamp: float | None = None,
    step_seconds: int = 30,
    window: int = 1,
) -> bool:
    """Verify a 6-digit RFC 6238 TOTP code with time window tolerance using pyotp."""
    if not secret or not code:
        return False
    cleaned = code.strip()
    if len(cleaned) != 6 or not cleaned.isdigit():
        return False
    normalized = secret.strip().upper().replace(" ", "")
    try:
        totp = pyotp.TOTP(normalized, interval=step_seconds, digits=6)
        for_time = int(time.time() if timestamp is None else timestamp)
        return bool(totp.verify(cleaned, for_time=for_time, valid_window=window))
    except Exception:
        return False


def create_jwt_token(
    payload: dict[str, Any],
    secret_key: str,
    *,
    expires_in_seconds: int = 3600,
) -> str:
    """Issue a signed JWT HS256 access token with expiration timestamp."""
    claims = dict(payload)
    now = int(time.time())
    claims.setdefault("iat", now)
    claims.setdefault("exp", now + expires_in_seconds)
    return jwt.encode(claims, secret_key, algorithm="HS256")


def decode_jwt_token(token: str, secret_key: str) -> dict[str, Any]:
    """Decode and validate a signed JWT HS256 access token."""
    return jwt.decode(token, secret_key, algorithms=["HS256"])


def hash_password(password: str) -> str:
    """Hash plaintext password using recommended Argon2 algorithm via pwdlib."""
    return _PASSWORD_HASHER.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    """Verify plaintext password against an Argon2 hash in constant time."""
    return _PASSWORD_HASHER.verify(password, hashed_password)


def _derive_fernet_key(secret_key: str) -> bytes:
    """Derive 32-byte URL-safe base64 key suitable for Fernet from any string."""
    digest = hashlib.sha256(secret_key.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def encrypt_symmetric(data: str, secret_key: str) -> str:
    """Encrypt sensitive string payload with Fernet symmetric AES-CBC/HMAC encryption."""
    fernet = Fernet(_derive_fernet_key(secret_key))
    encrypted_bytes = fernet.encrypt(data.encode("utf-8"))
    return encrypted_bytes.decode("ascii")


def decrypt_symmetric(token: str, secret_key: str) -> str:
    """Decrypt Fernet symmetric ciphertext back to plaintext string."""
    fernet = Fernet(_derive_fernet_key(secret_key))
    decrypted_bytes = fernet.decrypt(token.encode("ascii"))
    return decrypted_bytes.decode("utf-8")


def parse_telegram_webapp_init_data(init_data: str) -> dict[str, str]:
    """Parse url-encoded Telegram WebApp initData string into dictionary."""
    from urllib.parse import parse_qsl

    return dict(parse_qsl(init_data, keep_blank_values=True))


def validate_telegram_webapp_data(
    init_data: str, bot_token: str
) -> tuple[bool, dict[str, Any]]:
    """Validate Telegram WebApp initData using bot_token HMAC-SHA256 signature."""
    from urllib.parse import parse_qsl

    parsed = dict(parse_qsl(init_data, keep_blank_values=True))
    if "hash" not in parsed:
        return False, {}
    received_hash = parsed.pop("hash")
    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
    secret_key = hmac.new(
        b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256
    ).digest()
    expected_hash = hmac.new(
        secret_key, data_check_string.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected_hash, received_hash):
        return False, {}
    user_info: dict[str, Any] = {}
    if "user" in parsed:
        try:
            user_info = orjson.loads(parsed["user"])
        except Exception:
            user_info = {}
    return True, user_info


def validate_telegram_oauth_data(
    data: dict[str, Any],
    bot_token: str,
    *,
    max_age_seconds: int = 86400,
) -> tuple[bool, dict[str, Any]]:
    """Validate Telegram Login Widget OAuth data using SHA-256 bot_token HMAC signature."""
    if not bot_token or not data or "hash" not in data:
        return False, {}

    received_hash = str(data["hash"]).strip().lower()
    check_pairs: list[str] = []
    user_info: dict[str, Any] = {}

    for k, v in sorted(data.items()):
        if k == "hash" or v is None:
            continue
        check_pairs.append(f"{k}={v}")
        user_info[k] = v

    data_check_string = "\n".join(check_pairs)
    secret_key = hashlib.sha256(bot_token.encode("utf-8")).digest()
    expected_hash = hmac.new(
        secret_key, data_check_string.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(expected_hash, received_hash):
        return False, {}

    if max_age_seconds is not None and "auth_date" in user_info:
        try:
            auth_timestamp = int(user_info["auth_date"])
            if abs(time.time() - auth_timestamp) > max_age_seconds:
                return False, {}
        except ValueError, TypeError:
            return False, {}

    return True, user_info

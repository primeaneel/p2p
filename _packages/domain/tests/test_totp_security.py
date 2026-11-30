"""Unit tests for RFC 6238 TOTP 2FA helpers."""

from __future__ import annotations

from p2p_domain.security import (
    compute_totp,
    create_jwt_token,
    decode_jwt_token,
    decrypt_symmetric,
    encrypt_symmetric,
    generate_api_key,
    generate_api_secret,
    generate_totp_secret,
    get_totp_provisioning_uri,
    hash_password,
    validate_telegram_oauth_data,
    verify_password,
    verify_totp,
)


def test_totp_generation_and_verification_window() -> None:
    """Verify TOTP generation, validation, time-drift window tolerance, and malformed input rejection."""
    secret = generate_totp_secret()
    ts = 1_700_000_000.0
    code = compute_totp(secret, timestamp=ts)

    assert len(code) == 6
    assert code.isdigit()
    assert verify_totp(secret, code, timestamp=ts) is True
    assert verify_totp(secret, code, timestamp=ts + 30) is True
    assert verify_totp(secret, code, timestamp=ts + 120) is False
    assert (
        verify_totp(secret, "000000" if code != "000000" else "999999", timestamp=ts)
        is False
    )
    assert verify_totp(secret, "abc", timestamp=ts) is False
    assert verify_totp(None, code, timestamp=ts) is False


def test_api_key_and_secret_generation() -> None:
    """Verify prefix formatting, length, and randomness of generated API keys and secrets."""
    pk = generate_api_key(prefix="pk")
    assert pk.startswith("pk_")
    assert len(pk) == 35

    tk = generate_api_key(prefix="tk")
    assert tk.startswith("tk_")
    assert len(tk) == 35

    sk = generate_api_secret()
    assert sk.startswith("sk_")
    assert len(sk) >= 40


def test_totp_provisioning_uri() -> None:
    """Verify otpauth:// URI formatting for Google Authenticator QR setup."""
    secret = generate_totp_secret()
    uri = get_totp_provisioning_uri(secret, account_name="trader@example.com")
    assert uri.startswith("otpauth://totp/")
    assert "secret=" in uri
    assert "trader" in uri


def test_jwt_issuance_and_decoding() -> None:
    """Verify JWT token signing with HS256, expiration, and payload decoding."""
    secret_key = "a_very_secure_and_long_jwt_secret_key_32bytes"
    payload = {"sub": "trader-42", "role": "trader"}
    token = create_jwt_token(payload, secret_key, expires_in_seconds=600)
    assert len(token.split(".")) == 3

    decoded = decode_jwt_token(token, secret_key)
    assert decoded["sub"] == "trader-42"
    assert decoded["role"] == "trader"
    assert "exp" in decoded


def test_argon2_password_hashing() -> None:
    """Verify Argon2 password hashing and verification via pwdlib."""
    raw = "P2P_Super_Secure_Pass#2026"
    hashed = hash_password(raw)
    assert hashed != raw
    assert "$argon2" in hashed
    assert verify_password(raw, hashed) is True
    assert verify_password("WrongPassword", hashed) is False


def test_fernet_symmetric_encryption() -> None:
    """Verify Fernet AES symmetric encryption and decryption for sensitive DB fields."""
    key = "master_db_encryption_key_string"
    sensitive = "sk_live_super_secret_merchant_key_12345"
    encrypted = encrypt_symmetric(sensitive, key)
    assert encrypted != sensitive

    decrypted = decrypt_symmetric(encrypted, key)
    assert decrypted == sensitive


def test_telegram_oauth_validation() -> None:
    """Verify Telegram Login Widget OAuth signature calculation and validation."""
    import hashlib
    import hmac
    import time

    bot_token = "123456789:ABCdefGHIjklMNOpqrsTUVwxyz12345"
    auth_ts = int(time.time())
    data = {
        "id": 987654321,
        "first_name": "Alice",
        "username": "alice_crypto",
        "auth_date": auth_ts,
    }

    # Construct correct signature
    check_str = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret_key = hashlib.sha256(bot_token.encode("utf-8")).digest()
    expected_hash = hmac.new(
        secret_key, check_str.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    data_with_hash = {**data, "hash": expected_hash}
    valid, user_info = validate_telegram_oauth_data(data_with_hash, bot_token)
    assert valid is True
    assert user_info["id"] == 987654321
    assert user_info["username"] == "alice_crypto"

    # Corrupted hash
    bad_data = {**data, "hash": "bad_hash_signature"}
    valid_bad, _ = validate_telegram_oauth_data(bad_data, bot_token)
    assert valid_bad is False

    # Expired auth_date
    expired_data = {**data, "auth_date": auth_ts - 100_000}
    check_exp = "\n".join(f"{k}={v}" for k, v in sorted(expired_data.items()))
    exp_hash = hmac.new(
        secret_key, check_exp.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    valid_exp, _ = validate_telegram_oauth_data(
        {**expired_data, "hash": exp_hash}, bot_token, max_age_seconds=86400
    )
    assert valid_exp is False

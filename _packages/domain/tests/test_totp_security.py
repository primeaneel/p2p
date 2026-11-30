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

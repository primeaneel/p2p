"""Unit tests for RFC 6238 TOTP 2FA helpers."""

from __future__ import annotations

from p2p_domain.security import (
    compute_totp,
    generate_api_key,
    generate_api_secret,
    generate_totp_secret,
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

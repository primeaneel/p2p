"""Unit tests for RFC 6238 TOTP 2FA helpers."""

from __future__ import annotations

from p2p_domain.security import compute_totp, generate_totp_secret, verify_totp


def test_totp_generation_and_verification_window() -> None:
    secret = generate_totp_secret()
    ts = 1_700_000_000.0
    code = compute_totp(secret, timestamp=ts)

    assert len(code) == 6
    assert code.isdigit()
    assert verify_totp(secret, code, timestamp=ts) is True
    # Adjacent 30s window is accepted
    assert verify_totp(secret, code, timestamp=ts + 30) is True
    # Outside window is rejected
    assert verify_totp(secret, code, timestamp=ts + 120) is False
    # Wrong / malformed codes are rejected
    assert (
        verify_totp(secret, "000000" if code != "000000" else "999999", timestamp=ts)
        is False
    )
    assert verify_totp(secret, "abc", timestamp=ts) is False
    assert verify_totp(None, code, timestamp=ts) is False

"""Tests for local infrastructure mock server (rate provider, webhooks, payouts, telegram)."""

from __future__ import annotations

import importlib.util
import json
import sys
from decimal import Decimal
from pathlib import Path

from p2p_domain.security import compute_hmac_sha256

_ROOT = next(
    p for p in Path(__file__).resolve().parents if (p / "infrastructure").is_dir()
)
_MOCK_SERVER_PATH = _ROOT / "infrastructure" / "mocks" / "mock_server.py"
_SPEC = importlib.util.spec_from_file_location("mock_server", _MOCK_SERVER_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_MOCK_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules["mock_server"] = _MOCK_MOD
_SPEC.loader.exec_module(_MOCK_MOD)


def test_mock_server_rate_webhooks_payouts_and_telegram() -> None:
    state = _MOCK_MOD.MockState(
        rate_usdt_rub=Decimal("91.250000"),
        merchant_secret="sk_test_mock",
    )
    dispatch = _MOCK_MOD.dispatch_request

    assert dispatch(state, method="GET", path="/health") == (200, {"status": "ok"})

    status, rate_payload = dispatch(state, method="GET", path="/v1/rate/usdt-rub")
    assert status == 200
    assert rate_payload["rate"] == "91.250000"

    status, _ = dispatch(
        state,
        method="POST",
        path="/v1/rate/usdt-rub",
        raw_body=json.dumps({"rate": "94.500000"}).encode("utf-8"),
    )
    assert status == 200
    assert (
        dispatch(state, method="GET", path="/v1/rate/usdt-rub")[1]["rate"]
        == "94.500000"
    )

    # Inject 1 failure to test Celery retry simulation
    dispatch(
        state,
        method="POST",
        path="/v1/webhooks/mode",
        raw_body=json.dumps({"fail_next": 1}).encode("utf-8"),
    )
    body = json.dumps({"event_id": "evt-1", "status": "paid"}).encode("utf-8")
    sig = compute_hmac_sha256(secret="sk_test_mock", raw_body=body)

    first_status, _ = dispatch(
        state,
        method="POST",
        path="/v1/webhooks/p2p",
        headers={"X-Signature": sig},
        raw_body=body,
    )
    assert first_status == 503

    second_status, second_body = dispatch(
        state,
        method="POST",
        path="/v1/webhooks/p2p",
        headers={"X-Signature": sig},
        raw_body=body,
    )
    assert second_status == 200
    assert second_body["signature_valid"] is True

    events = dispatch(state, method="GET", path="/v1/webhooks/events")[1]["events"]
    assert len(events) == 1
    assert events[0]["payload"]["event_id"] == "evt-1"

    payout_status, payout_body = dispatch(
        state,
        method="POST",
        path="/v1/blockchain/payouts",
        raw_body=json.dumps(
            {
                "withdrawal_id": "w-1",
                "target_address": "TRC20_TEST",
                "amount_usdt": "50.000000",
            }
        ).encode("utf-8"),
    )
    assert payout_status == 200
    assert payout_body["tx_hash"].startswith("0xmock")
    assert (
        len(dispatch(state, method="GET", path="/v1/blockchain/payouts")[1]["payouts"])
        == 1
    )

    tg_status, _ = dispatch(
        state,
        method="POST",
        path="/v1/telegram/sendMessage",
        raw_body=json.dumps(
            {"chat_id": "12345", "text": "New QR order 5000 RUB"}
        ).encode("utf-8"),
    )
    assert tg_status == 200
    assert (
        len(dispatch(state, method="GET", path="/v1/telegram/messages")[1]["messages"])
        == 1
    )

"""Lightweight stdlib mock server for local P2P MVP external dependencies.

Simulates:
- Exchange Rate Provider (`GET/POST /v1/rate/usdt-rub`)
- Merchant Webhook Receiver with retry-failure injection (`POST /v1/webhooks/p2p`)
- USDT/TRC-20 Payout Gateway (`POST/GET /v1/blockchain/payouts`)
- Trader Telegram Bot Sink (`POST/GET /v1/telegram/sendMessage`)
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse


@dataclass
class MockState:
    """Thread-safe in-memory state for all local mock endpoints."""

    rate_usdt_rub: Decimal = Decimal("90.000000")
    merchant_secret: str = "sk_dev_merchant_secret"
    webhook_fail_next: int = 0
    webhook_events: list[dict[str, Any]] = field(default_factory=list)
    payouts: list[dict[str, Any]] = field(default_factory=list)
    telegram_messages: list[dict[str, Any]] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)


def _handle_get(state: MockState, path: str) -> tuple[int, dict[str, Any]]:
    if path == "/health":
        return HTTPStatus.OK, {"status": "ok"}

    with state.lock:
        if path == "/v1/rate/usdt-rub":
            return HTTPStatus.OK, {
                "pair": "USDT/RUB",
                "rate": f"{state.rate_usdt_rub:.6f}",
                "source": "mock-exchange",
                "updated_at": datetime.now(UTC).isoformat(),
            }
        if path == "/v1/webhooks/events":
            return HTTPStatus.OK, {
                "fail_next": state.webhook_fail_next,
                "events": list(reversed(state.webhook_events)),
            }
        if path == "/v1/blockchain/payouts":
            return HTTPStatus.OK, {"payouts": list(reversed(state.payouts))}
        if path == "/v1/telegram/messages":
            return HTTPStatus.OK, {"messages": list(reversed(state.telegram_messages))}

    return HTTPStatus.NOT_FOUND, {"error": "not_found"}


def _handle_post(
    state: MockState,
    path: str,
    headers: dict[str, str],
    raw_body: bytes,
) -> tuple[int, dict[str, Any]]:
    try:
        data: dict[str, Any] = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except UnicodeDecodeError, json.JSONDecodeError:
        return HTTPStatus.BAD_REQUEST, {"error": "invalid_json"}

    if path == "/v1/rate/usdt-rub":
        raw_rate = str(data.get("rate", "")).strip()
        try:
            new_rate = Decimal(raw_rate).quantize(Decimal("0.000001"))
        except InvalidOperation:
            return HTTPStatus.BAD_REQUEST, {"error": "invalid_rate"}
        if new_rate <= Decimal("0"):
            return HTTPStatus.BAD_REQUEST, {"error": "rate_must_be_positive"}
        with state.lock:
            state.rate_usdt_rub = new_rate
        return HTTPStatus.OK, {"pair": "USDT/RUB", "rate": f"{new_rate:.6f}"}

    if path == "/v1/webhooks/mode":
        fail_next = int(data.get("fail_next", 0))
        secret = data.get("merchant_secret")
        with state.lock:
            state.webhook_fail_next = max(0, fail_next)
            if isinstance(secret, str) and secret:
                state.merchant_secret = secret
            current_fail_next = state.webhook_fail_next
        return HTTPStatus.OK, {"fail_next": current_fail_next}

    if path == "/v1/webhooks/p2p":
        provided_sig = headers.get("x-signature", "").strip().lower()
        with state.lock:
            expected_sig = hmac.new(
                state.merchant_secret.encode("utf-8"),
                raw_body,
                hashlib.sha256,
            ).hexdigest()
            sig_valid = bool(provided_sig) and hmac.compare_digest(
                expected_sig, provided_sig
            )
            if state.webhook_fail_next > 0:
                state.webhook_fail_next -= 1
                return HTTPStatus.SERVICE_UNAVAILABLE, {
                    "error": "simulated_webhook_failure",
                    "remaining_failures": state.webhook_fail_next,
                }
            record = {
                "received_at": datetime.now(UTC).isoformat(),
                "signature_valid": sig_valid,
                "payload": data,
            }
            state.webhook_events.append(record)
        return HTTPStatus.OK, {"received": True, "signature_valid": sig_valid}

    if path == "/v1/blockchain/payouts":
        withdrawal_id = str(data.get("withdrawal_id", ""))
        target_address = str(data.get("target_address", ""))
        amount_usdt = str(data.get("amount_usdt", "0.000000"))
        digest = hashlib.sha256(
            f"{withdrawal_id}:{target_address}:{amount_usdt}".encode()
        ).hexdigest()
        payout_record = {
            "withdrawal_id": withdrawal_id,
            "target_address": target_address,
            "amount_usdt": amount_usdt,
            "tx_hash": f"0xmock{digest[:56]}",
            "status": "broadcasted",
            "created_at": datetime.now(UTC).isoformat(),
        }
        with state.lock:
            state.payouts.append(payout_record)
        return HTTPStatus.OK, payout_record

    if path == "/v1/telegram/sendMessage":
        msg_record = {
            "chat_id": data.get("chat_id"),
            "text": data.get("text", ""),
            "sent_at": datetime.now(UTC).isoformat(),
        }
        with state.lock:
            state.telegram_messages.append(msg_record)
        return HTTPStatus.OK, {"ok": True, "result": msg_record}

    return HTTPStatus.NOT_FOUND, {"error": "not_found"}


def dispatch_request(
    state: MockState,
    *,
    method: str,
    path: str,
    headers: dict[str, str] | None = None,
    raw_body: bytes = b"",
) -> tuple[int, dict[str, Any]]:
    """Dispatch a mock HTTP request against MockState."""
    clean_path = urlparse(path).path
    normalized_headers = {k.lower(): v for k, v in (headers or {}).items()}
    if method.upper() == "GET":
        return _handle_get(state, clean_path)
    if method.upper() == "POST":
        return _handle_post(state, clean_path, normalized_headers, raw_body)
    return HTTPStatus.METHOD_NOT_ALLOWED, {"error": "method_not_allowed"}


def create_mock_handler(state: MockState) -> type[BaseHTTPRequestHandler]:
    """Create an HTTP request handler bound to a MockState instance."""

    class MockRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: object) -> None:
            del format, args

        def _send_json(self, status_code: int, payload: Any) -> None:
            body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_raw_body(self) -> bytes:
            length = int(self.headers.get("Content-Length", "0") or "0")
            return self.rfile.read(length) if length > 0 else b""

        def do_GET(self) -> None:
            status_code, payload = dispatch_request(
                state,
                method="GET",
                path=self.path,
            )
            self._send_json(status_code, payload)

        def do_POST(self) -> None:
            raw_body = self._read_raw_body()
            header_map = {k: v for k, v in self.headers.items()}
            status_code, payload = dispatch_request(
                state,
                method="POST",
                path=self.path,
                headers=header_map,
                raw_body=raw_body,
            )
            self._send_json(status_code, payload)

    return MockRequestHandler


def build_server(
    host: str = "0.0.0.0",
    port: int = 8090,
    state: MockState | None = None,
) -> ThreadingHTTPServer:
    """Build a ThreadingHTTPServer serving all mock endpoints."""
    resolved_state = state or MockState(
        rate_usdt_rub=Decimal(os.environ.get("MOCK_INITIAL_RATE", "90.000000")),
        merchant_secret=os.environ.get(
            "MOCK_MERCHANT_SECRET", "sk_dev_merchant_secret"
        ),
    )
    handler = create_mock_handler(resolved_state)
    return ThreadingHTTPServer((host, port), handler)


if __name__ == "__main__":
    listen_host = os.environ.get("MOCK_HOST", "0.0.0.0")
    listen_port = int(os.environ.get("MOCK_PORT", "8090"))
    server = build_server(host=listen_host, port=listen_port)
    server.serve_forever()

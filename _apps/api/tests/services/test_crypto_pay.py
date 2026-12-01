"""Tests for CryptoPayClient service: mock mode, real HTTP requests, error handling."""

from decimal import Decimal

import httpx
import pytest
from p2p_api.core.config import Settings
from p2p_api.services.crypto_pay import CryptoPayClient, CryptoPayError


@pytest.mark.anyio
async def test_crypto_pay_client_mock_methods():
    settings = Settings(
        crypto_pay_enabled=True,
        crypto_pay_mock=True,
        crypto_pay_api_token="mock_token",
    )
    client = CryptoPayClient(settings)

    me = await client.get_me()
    assert me["bot_username"] == "CryptoBot"

    balances = await client.get_balance()
    assert len(balances) == 1
    assert balances[0]["currency_code"] == "USDT"

    invoice = await client.create_invoice(
        amount=Decimal("100.000000"),
        asset="USDT",
        description="Deposit",
        payload="user_123",
    )
    assert invoice.amount == Decimal("100.000000")
    assert invoice.status == "active"
    assert "https://t.me/send?start=" in invoice.bot_invoice_url

    transfer = await client.transfer(
        user_id=12345678,
        amount=Decimal("50.000000"),
        asset="USDT",
        spend_id="spend_123",
        comment="Payout",
    )
    assert transfer.amount == Decimal("50.000000")
    assert transfer.status == "completed"
    assert transfer.user_id == 12345678


@pytest.mark.anyio
async def test_crypto_pay_client_real_http_calls(monkeypatch):
    settings = Settings(
        crypto_pay_enabled=True,
        crypto_pay_mock=False,
        crypto_pay_api_token="real_test_token_123",
        crypto_pay_base_url="https://pay.crypt.bot/api",
    )

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Crypto-Pay-API-Token") == "real_test_token_123"
        if request.url.path == "/api/getMe":
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": {
                        "app_id": 42,
                        "name": "App",
                        "bot_username": "CryptoBot",
                    },
                },
            )
        if request.url.path == "/api/createInvoice":
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": {
                        "invoice_id": 777,
                        "status": "active",
                        "hash": "h777",
                        "asset": "USDT",
                        "amount": "20.000000",
                        "pay_url": "https://t.me/CryptoBot?start=IV777",
                        "bot_invoice_url": "https://t.me/send?start=IV777",
                    },
                },
            )
        if request.url.path == "/api/transfer":
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": {
                        "transfer_id": 888,
                        "user_id": 99999,
                        "asset": "USDT",
                        "amount": "20.000000",
                        "status": "completed",
                    },
                },
            )
        return httpx.Response(
            404, json={"ok": False, "error": {"code": 404, "name": "NOT_FOUND"}}
        )

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = CryptoPayClient(settings, http_client=http_client)

        me = await client.get_me()
        assert me["app_id"] == 42

        inv = await client.create_invoice(amount=Decimal("20.000000"))
        assert inv.invoice_id == 777

        tr = await client.transfer(user_id=99999, amount=Decimal("20.000000"))
        assert tr.transfer_id == 888


@pytest.mark.anyio
async def test_crypto_pay_client_error_handling():
    settings = Settings(
        crypto_pay_enabled=True,
        crypto_pay_mock=False,
        crypto_pay_api_token="error_token",
    )

    async def mock_error_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "ok": False,
                "error": {"code": 400, "name": "INSUFFICIENT_FUNDS"},
            },
        )

    transport = httpx.MockTransport(mock_error_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = CryptoPayClient(settings, http_client=http_client)
        with pytest.raises(CryptoPayError, match="INSUFFICIENT_FUNDS"):
            await client.transfer(user_id=123, amount=Decimal("100.000000"))

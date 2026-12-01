"""Telegram @send (Crypto Bot / Crypto Pay API) integration service."""

from __future__ import annotations

import logging
import random
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

import httpx
from p2p_domain.crypto_pay import CryptoPayInvoice, CryptoPayTransfer
from p2p_domain.finance import quantize_usdt

from p2p_api.core.config import Settings

logger = logging.getLogger("p2p_api.services.crypto_pay")


class CryptoPayError(Exception):
    """Raised when Crypto Pay API returns an error or fails."""


class CryptoPayClient:
    """Async client for interacting with Telegram Crypto Pay API (t.me/send / @CryptoBot)."""

    def __init__(
        self, settings: Settings, http_client: httpx.AsyncClient | None = None
    ) -> None:
        self._settings = settings
        self._token = settings.crypto_pay_api_token or ""
        self._base_url = settings.crypto_pay_base_url.rstrip("/")
        self._mock = (
            settings.crypto_pay_mock
            or not self._token
            or self._token.startswith("mock")
        )
        self._client = http_client

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is not None:
            return self._client
        return httpx.AsyncClient(timeout=10.0)

    async def _post(
        self, method: str, json_data: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Execute POST request against Crypto Pay API."""
        url = f"{self._base_url}/{method}"
        headers = {
            "Crypto-Pay-API-Token": self._token,
            "Content-Type": "application/json",
        }
        client = await self._get_client()
        try:
            response = await client.post(url, json=json_data or {}, headers=headers)
            data = response.json()
        except Exception as exc:
            logger.error(
                "Crypto Pay API HTTP request failed",
                extra={"method": method, "error": str(exc)},
            )
            raise CryptoPayError(f"HTTP request to Crypto Pay failed: {exc}") from exc

        if not data.get("ok"):
            error_info = data.get("error", {})
            msg = f"Crypto Pay API error: {error_info.get('name', 'UNKNOWN')} ({error_info.get('code')})"
            logger.error(
                "Crypto Pay API returned error response",
                extra={"method": method, "error": error_info},
            )
            raise CryptoPayError(msg)

        return data.get("result", {})

    async def get_me(self) -> dict[str, Any]:
        """Test API token authentication and retrieve bot info."""
        if self._mock:
            return {
                "app_id": 9999,
                "name": "P2P Processing Bot (Mock)",
                "bot_username": "CryptoBot",
            }
        return await self._post("getMe")

    async def get_balance(self) -> list[dict[str, Any]]:
        """Retrieve current balance across supported assets."""
        if self._mock:
            return [
                {
                    "currency_code": self._settings.crypto_pay_asset,
                    "available": "50000.000000",
                    "onhold": "0.000000",
                }
            ]
        result = await self._post("getBalance")
        return list(result) if isinstance(result, list) else []

    async def create_invoice(
        self,
        amount: Decimal,
        asset: str = "USDT",
        description: str | None = None,
        payload: str | None = None,
        expires_in: int | None = None,
    ) -> CryptoPayInvoice:
        """Create a new payment invoice in Crypto Pay (@send)."""
        quantized = quantize_usdt(amount)
        if quantized <= Decimal("0.000000"):
            raise CryptoPayError("Invoice amount must be positive")

        if self._mock:
            mock_id = random.randint(100_000, 999_999)
            now = datetime.now(UTC)
            return CryptoPayInvoice(
                invoice_id=mock_id,
                status="active",
                hash=f"mock_hash_{mock_id}",
                asset=asset,
                amount=quantized,
                pay_url=f"https://t.me/CryptoBot?start=IV{mock_id}",
                bot_invoice_url=f"https://t.me/send?start=IV{mock_id}",
                description=description,
                payload=payload,
                created_at=now,
            )

        payload_dict: dict[str, Any] = {
            "asset": asset,
            "amount": str(quantized),
        }
        if description:
            payload_dict["description"] = description
        if payload:
            payload_dict["payload"] = payload
        if expires_in:
            payload_dict["expires_in"] = expires_in
        elif self._settings.crypto_pay_invoice_expires_in_seconds:
            payload_dict["expires_in"] = (
                self._settings.crypto_pay_invoice_expires_in_seconds
            )

        result = await self._post("createInvoice", payload_dict)
        return CryptoPayInvoice.from_api_dict(result)

    async def transfer(
        self,
        user_id: int,
        amount: Decimal,
        asset: str = "USDT",
        spend_id: str | None = None,
        comment: str | None = None,
    ) -> CryptoPayTransfer:
        """Send instant payout/coins to user's Telegram ID via Crypto Pay."""
        quantized = quantize_usdt(amount)
        if quantized <= Decimal("0.000000"):
            raise CryptoPayError("Transfer amount must be positive")

        if self._mock:
            mock_transfer_id = random.randint(100_000, 999_999)
            now = datetime.now(UTC)
            return CryptoPayTransfer(
                transfer_id=mock_transfer_id,
                user_id=user_id,
                asset=asset,
                amount=quantized,
                status="completed",
                completed_at=now,
                comment=comment,
            )

        payload_dict: dict[str, Any] = {
            "user_id": user_id,
            "asset": asset,
            "amount": str(quantized),
            "spend_id": spend_id or str(uuid4()),
        }
        if comment:
            payload_dict["comment"] = comment

        result = await self._post("transfer", payload_dict)
        return CryptoPayTransfer.from_api_dict(result)

    async def get_invoices(
        self,
        invoice_ids: list[int] | None = None,
        status: str | None = None,
    ) -> list[CryptoPayInvoice]:
        """Fetch list of invoices from Crypto Pay API."""
        if self._mock:
            return []

        payload_dict: dict[str, Any] = {}
        if invoice_ids:
            payload_dict["invoice_ids"] = ",".join(str(i) for i in invoice_ids)
        if status:
            payload_dict["status"] = status

        result = await self._post("getInvoices", payload_dict)
        items = result.get("items", []) if isinstance(result, dict) else result
        return [CryptoPayInvoice.from_api_dict(item) for item in items]

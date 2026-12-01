"""Telegram @send (Crypto Bot / Crypto Pay API) domain models and security functions."""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from p2p_domain.finance import quantize_usdt


def compute_crypto_pay_signature(api_token: str, raw_body: bytes) -> str:
    """Compute HMAC-SHA256 signature for Crypto Pay API payload.

    Algorithm:
    1. secret = SHA256(api_token)
    2. signature = HMAC-SHA256(secret, raw_body).hexdigest()
    """
    secret = hashlib.sha256(api_token.encode("utf-8")).digest()
    return hmac.new(secret, raw_body, hashlib.sha256).hexdigest()


def verify_crypto_pay_signature(
    api_token: str,
    raw_body: bytes,
    received_signature: str,
) -> bool:
    """Verify Crypto Pay API webhook signature using constant-time comparison."""
    if not api_token or not received_signature:
        return False
    expected = compute_crypto_pay_signature(api_token, raw_body)
    return hmac.compare_digest(expected.lower(), received_signature.strip().lower())


@dataclass(frozen=True, slots=True)
class CryptoPayInvoice:
    """Represents a Crypto Pay (@send / @CryptoBot) payment invoice."""

    invoice_id: int
    status: str
    hash: str
    asset: str
    amount: Decimal
    pay_url: str
    bot_invoice_url: str
    description: str | None = None
    payload: str | None = None
    fee_asset: str | None = None
    fee_amount: Decimal | None = None
    paid_at: datetime | None = None
    created_at: datetime | None = None

    @classmethod
    def from_api_dict(cls, data: dict[str, Any]) -> CryptoPayInvoice:
        """Parse invoice dictionary returned by Crypto Pay API."""
        paid_at_raw = data.get("paid_at")
        paid_at = None
        if paid_at_raw:
            try:
                paid_at = datetime.fromisoformat(paid_at_raw.replace("Z", "+00:00"))
            except ValueError, TypeError:
                paid_at = None

        created_at_raw = data.get("created_at")
        created_at = None
        if created_at_raw:
            try:
                created_at = datetime.fromisoformat(
                    created_at_raw.replace("Z", "+00:00")
                )
            except ValueError, TypeError:
                created_at = None

        fee_amount_raw = data.get("fee_amount")
        fee_amount = (
            quantize_usdt(Decimal(str(fee_amount_raw)))
            if fee_amount_raw is not None
            else None
        )

        return cls(
            invoice_id=int(data["invoice_id"]),
            status=str(data.get("status", "active")),
            hash=str(data.get("hash", "")),
            asset=str(data.get("asset", "USDT")),
            amount=quantize_usdt(Decimal(str(data["amount"]))),
            pay_url=str(data.get("pay_url", "")),
            bot_invoice_url=str(
                data.get("bot_invoice_url", data.get("mini_app_invoice_url", ""))
            ),
            description=data.get("description"),
            payload=data.get("payload"),
            fee_asset=data.get("fee_asset"),
            fee_amount=fee_amount,
            paid_at=paid_at,
            created_at=created_at,
        )


@dataclass(frozen=True, slots=True)
class CryptoPayTransfer:
    """Represents an instant payout/transfer via Crypto Pay API."""

    transfer_id: int
    user_id: int
    asset: str
    amount: Decimal
    status: str
    completed_at: datetime | None = None
    comment: str | None = None

    @classmethod
    def from_api_dict(cls, data: dict[str, Any]) -> CryptoPayTransfer:
        """Parse transfer dictionary returned by Crypto Pay API."""
        completed_at_raw = data.get("completed_at")
        completed_at = None
        if completed_at_raw:
            try:
                completed_at = datetime.fromisoformat(
                    completed_at_raw.replace("Z", "+00:00")
                )
            except ValueError, TypeError:
                completed_at = None

        return cls(
            transfer_id=int(data["transfer_id"]),
            user_id=int(data["user_id"]),
            asset=str(data.get("asset", "USDT")),
            amount=quantize_usdt(Decimal(str(data["amount"]))),
            status=str(data.get("status", "completed")),
            completed_at=completed_at,
            comment=data.get("comment"),
        )

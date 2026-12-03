"""Tron Hot Wallet transaction signer and automated TRC-20 payout service."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import httpx
from p2p_domain.blockchain import (
    SUN_PER_TRX,
    USDT_TRC20_UNIT,
    is_valid_trc20_address,
)
from p2p_domain.enums import WithdrawalStatus
from p2p_domain.exceptions import (
    InvalidOrderStateError,
    InvalidPayloadError,
    WithdrawalPolicyError,
)
from p2p_domain.finance import ZERO_USDT, quantize_usdt
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tronpy import Tron
from tronpy.keys import PrivateKey
from tronpy.providers import HTTPProvider

from p2p_api.core.config import Settings
from p2p_api.db.models import Withdrawal
from p2p_api.db.redis import is_circuit_breaker_active
from p2p_api.services.audit import record_audit_log
from p2p_api.services.finance_ops import confirm_withdrawal
from p2p_api.services.tron_energy import TronFeeStationService

if TYPE_CHECKING:
    from redis.asyncio import Redis

logger = logging.getLogger(__name__)

DAILY_SPENT_KEY_PREFIX = "tron:signer:daily_spent"


@dataclass(frozen=True, slots=True)
class SignerPayoutResult:
    """Outcome of an automated Hot Wallet TRC-20 payout execution."""

    withdrawal_id: UUID
    tx_hash: str
    amount_usdt: Decimal
    target_address: str
    energy_rented: bool = False


class TronSignerService:
    """Builds, signs, and broadcasts TRX and TRC-20 USDT transactions on Tron."""

    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.AsyncClient | None = None,
        redis_client: Redis | None = None,
    ) -> None:
        self.settings = settings
        self._http_client = http_client
        self.redis_client = redis_client

    def _build_tron_client(self) -> Tron:
        provider = HTTPProvider(
            endpoint_uri=self.settings.tron_api_url.rstrip("/"),
            api_key=self.settings.tron_api_key or None,
        )
        return Tron(provider=provider)

    def _get_headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.settings.tron_api_key:
            headers["TRON-PRO-API-KEY"] = self.settings.tron_api_key.strip()
        return headers

    async def get_trx_balance(self, address: str) -> Decimal:
        """Fetch current TRX balance for a Tron address."""
        if not is_valid_trc20_address(address):
            raise InvalidPayloadError(f"Invalid Tron address: {address}")

        if self.settings.tron_signer_mock:
            return Decimal("100.000000")

        url = f"{self.settings.tron_api_url.rstrip('/')}/v1/accounts/{address}"
        client = self._http_client or httpx.AsyncClient(timeout=10.0)
        close_client = self._http_client is None
        try:
            resp = await client.get(url, headers=self._get_headers())
            if resp.status_code != 200:
                return Decimal("0.000000")
            data = resp.json().get("data")
            if not data or not isinstance(data, list):
                return Decimal("0.000000")
            balance_sun = int(data[0].get("balance", 0))
            return Decimal(balance_sun) / SUN_PER_TRX
        finally:
            if close_client:
                await client.aclose()

    async def get_trc20_balance(self, address: str) -> Decimal:
        """Fetch current TRC-20 USDT balance for a Tron address."""
        if not is_valid_trc20_address(address):
            raise InvalidPayloadError(f"Invalid Tron address: {address}")

        if self.settings.tron_signer_mock:
            return ZERO_USDT

        url = f"{self.settings.tron_api_url.rstrip('/')}/v1/accounts/{address}"
        client = self._http_client or httpx.AsyncClient(timeout=10.0)
        close_client = self._http_client is None
        try:
            resp = await client.get(url, headers=self._get_headers())
            if resp.status_code != 200:
                return ZERO_USDT
            data = resp.json().get("data")
            if not data or not isinstance(data, list):
                return ZERO_USDT
            trc20_list = data[0].get("trc20", [])
            if not self.settings.tron_usdt_contract:
                return ZERO_USDT
            contract = self.settings.tron_usdt_contract.strip()
            for entry in trc20_list:
                if isinstance(entry, dict) and contract in entry:
                    raw_amount = int(entry[contract])
                    return quantize_usdt(Decimal(raw_amount) / USDT_TRC20_UNIT)
            return ZERO_USDT
        finally:
            if close_client:
                await client.aclose()

    async def send_trx(
        self,
        *,
        from_private_key_hex: str,
        to_address: str,
        amount_trx: Decimal,
    ) -> str:
        """Sign and broadcast a native TRX transfer, returning tx_hash."""
        if not is_valid_trc20_address(to_address):
            raise InvalidPayloadError(f"Invalid destination Tron address: {to_address}")
        if amount_trx <= Decimal("0"):
            raise InvalidPayloadError("TRX amount must be positive")

        if self.settings.tron_signer_mock:
            return f"mock_trx_{uuid4().hex[:24]}"

        amount_sun = int((amount_trx * SUN_PER_TRX).to_integral_value())

        def _broadcast() -> str:
            client: Any = self._build_tron_client()
            priv_key = PrivateKey(bytes.fromhex(from_private_key_hex))
            from_addr = priv_key.public_key.to_base58check_address()
            txn = (
                client.trx.transfer(from_addr, to_address, amount_sun)
                .build()
                .sign(priv_key)
            )
            result: dict[str, Any] = txn.broadcast().wait()
            txid = str(result.get("id") or txn.txid)
            return txid

        return await asyncio.to_thread(_broadcast)

    async def send_trc20_usdt(
        self,
        *,
        from_private_key_hex: str,
        to_address: str,
        amount_usdt: Decimal,
    ) -> str:
        """Sign and broadcast a TRC-20 USDT transfer, returning tx_hash."""
        if not is_valid_trc20_address(to_address):
            raise InvalidPayloadError(f"Invalid destination Tron address: {to_address}")
        normalized = quantize_usdt(amount_usdt)
        if normalized <= ZERO_USDT:
            raise InvalidPayloadError("USDT amount must be positive")

        if self.settings.tron_signer_mock:
            return f"mock_trc20_{uuid4().hex[:24]}"

        amount_units = int((normalized * USDT_TRC20_UNIT).to_integral_value())
        if not self.settings.tron_usdt_contract:
            raise InvalidPayloadError("TRON USDT contract address is not configured")
        contract_addr = self.settings.tron_usdt_contract.strip()

        def _broadcast() -> str:
            client: Any = self._build_tron_client()
            priv_key = PrivateKey(bytes.fromhex(from_private_key_hex))
            from_addr = priv_key.public_key.to_base58check_address()
            contract: Any = client.get_contract(contract_addr)
            txn = (
                contract.functions.transfer(to_address, amount_units)
                .with_owner(from_addr)
                .fee_limit(30_000_000)
                .build()
                .sign(priv_key)
            )
            result: dict[str, Any] = txn.broadcast().wait()
            txid = str(result.get("id") or txn.txid)
            return txid

        return await asyncio.to_thread(_broadcast)

    async def _get_daily_spent_usdt(self, session: AsyncSession) -> Decimal:
        """Compute total USDT paid out today via completed TRC-20 withdrawals."""
        today_start = datetime.now(UTC).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        stmt = select(func.coalesce(func.sum(Withdrawal.amount_usdt), ZERO_USDT)).where(
            Withdrawal.status == WithdrawalStatus.COMPLETED.value,
            Withdrawal.completed_at >= today_start,
        )
        spent = (await session.execute(stmt)).scalar_one()
        return quantize_usdt(Decimal(str(spent)))

    async def process_withdrawal_payout(
        self,
        session: AsyncSession,
        *,
        withdrawal_id: UUID,
    ) -> SignerPayoutResult:
        """Validate limits & energy, broadcast TRC-20 payout from Hot Wallet, and confirm withdrawal."""
        if self.redis_client is not None and await is_circuit_breaker_active(
            self.redis_client
        ):
            raise InvalidOrderStateError(
                "Circuit breaker is active; automated payouts are suspended"
            )

        stmt = (
            select(Withdrawal).where(Withdrawal.id == withdrawal_id).with_for_update()
        )
        withdrawal = (await session.execute(stmt)).scalar_one_or_none()
        if withdrawal is None:
            raise InvalidPayloadError(f"Withdrawal {withdrawal_id} not found")
        if withdrawal.status != WithdrawalStatus.PENDING.value:
            raise InvalidOrderStateError(
                f"Withdrawal {withdrawal_id} is not pending (status={withdrawal.status})"
            )
        if not is_valid_trc20_address(withdrawal.target_address):
            raise WithdrawalPolicyError(
                f"Withdrawal {withdrawal_id} target '{withdrawal.target_address}' is not a TRC-20 address"
            )

        if withdrawal.amount_usdt > self.settings.tron_signer_max_single_usdt:
            raise WithdrawalPolicyError(
                f"Withdrawal {withdrawal.amount_usdt} exceeds single payout limit "
                f"{self.settings.tron_signer_max_single_usdt}"
            )

        daily_spent = await self._get_daily_spent_usdt(session)
        if (
            daily_spent + withdrawal.amount_usdt
            > self.settings.tron_signer_daily_limit_usdt
        ):
            raise WithdrawalPolicyError(
                f"Daily signer payout limit ({self.settings.tron_signer_daily_limit_usdt} USDT) reached"
            )

        hot_wallet_addr = (self.settings.tron_hot_wallet_address or "").strip()
        hot_wallet_priv = (self.settings.tron_hot_wallet_private_key or "").strip()
        if not self.settings.tron_signer_mock and (
            not hot_wallet_addr or not hot_wallet_priv
        ):
            raise InvalidPayloadError(
                "Hot wallet address and private key must be configured for automated payouts"
            )

        if hot_wallet_addr and not self.settings.tron_signer_mock:
            trx_balance = await self.get_trx_balance(hot_wallet_addr)
            if trx_balance < self.settings.tron_signer_min_trx_balance:
                raise WithdrawalPolicyError(
                    f"Hot wallet TRX balance ({trx_balance}) below minimum threshold "
                    f"{self.settings.tron_signer_min_trx_balance}"
                )

        energy_rented = False
        if (
            self.settings.tron_fee_station_enabled
            and hot_wallet_addr
            and is_valid_trc20_address(hot_wallet_addr)
        ):
            fee_station = TronFeeStationService(
                self.settings,
                http_client=self._http_client,
                redis_client=self.redis_client,
            )
            try:
                resources = await fee_station.get_account_resources(hot_wallet_addr)
                if resources.energy_available < self.settings.tron_energy_min_threshold:
                    await fee_station.rent_energy(
                        recipient_address=hot_wallet_addr,
                        energy_amount=self.settings.tron_energy_min_threshold,
                        duration_hours=self.settings.tron_energy_rental_duration_hours,
                    )
                    energy_rented = True
            except Exception as exc:
                logger.warning("Fee station check/rental skipped: %s", exc)

        tx_hash = await self.send_trc20_usdt(
            from_private_key_hex=hot_wallet_priv,
            to_address=withdrawal.target_address,
            amount_usdt=withdrawal.amount_usdt,
        )

        confirmed = await confirm_withdrawal(
            session,
            withdrawal_id=withdrawal.id,
            tx_hash=tx_hash,
        )
        await record_audit_log(
            session,
            actor_type="system",
            actor_id="tron_signer",
            action="withdrawal.auto_signed",
            payload={
                "withdrawal_id": str(confirmed.id),
                "target_address": confirmed.target_address,
                "amount_usdt": str(confirmed.amount_usdt),
                "tx_hash": tx_hash,
                "energy_rented": energy_rented,
            },
        )
        await session.commit()

        return SignerPayoutResult(
            withdrawal_id=confirmed.id,
            tx_hash=tx_hash,
            amount_usdt=confirmed.amount_usdt,
            target_address=confirmed.target_address,
            energy_rented=energy_rented,
        )

    async def process_pending_withdrawals(
        self,
        session: AsyncSession,
        *,
        limit: int = 10,
    ) -> list[SignerPayoutResult]:
        """Process eligible pending TRC-20 withdrawals up to the batch limit."""
        stmt = (
            select(Withdrawal)
            .where(Withdrawal.status == WithdrawalStatus.PENDING.value)
            .order_by(Withdrawal.created_at.asc())
            .limit(limit)
        )
        pending = list((await session.execute(stmt)).scalars().all())
        results: list[SignerPayoutResult] = []
        for w in pending:
            if not is_valid_trc20_address(w.target_address):
                continue
            try:
                res = await self.process_withdrawal_payout(
                    session,
                    withdrawal_id=w.id,
                )
                results.append(res)
            except Exception as exc:
                logger.warning(
                    "Skipping automated payout for withdrawal %s: %s", w.id, exc
                )
        return results

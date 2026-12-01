"""Tron Energy Optimization & Fee Station service for TRC-20 USDT payout cost reduction."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import httpx
from p2p_domain.blockchain import (
    DEFAULT_RENTAL_SUN_PER_ENERGY,
    DEFAULT_TRC20_ENERGY_NEW_ACCOUNT,
    DEFAULT_TRC20_ENERGY_REQUIRED,
    SUN_PER_TRX,
    EnergyRentalOrder,
    EnergySavingsCalculation,
    calculate_energy_savings,
    is_valid_trc20_address,
)
from p2p_domain.exceptions import FeeStationError, InvalidPayloadError

if TYPE_CHECKING:
    from redis.asyncio import Redis

    from p2p_api.core.config import Settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class TronAccountResources:
    """Snapshot of account energy, bandwidth, and TRX balance from Tron network."""

    address: str
    energy_limit: int
    energy_used: int
    energy_available: int
    bandwidth_limit: int
    bandwidth_used: int
    bandwidth_available: int
    trx_balance: Decimal


class TronFeeStationService:
    """Service orchestrating Tron Energy inspection, savings calculation, and rental delegation."""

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

    def _get_http_client(self) -> httpx.AsyncClient:
        return self._http_client or httpx.AsyncClient(timeout=10.0)

    async def get_account_resources(self, address: str) -> TronAccountResources:
        """Query account Energy, Bandwidth, and TRX balance from TronGrid REST API."""
        if not is_valid_trc20_address(address):
            raise InvalidPayloadError(f"Invalid Tron address: {address}")

        url = f"{self.settings.tron_api_url.rstrip('/')}/v1/accounts/{address}"
        headers = {"Accept": "application/json"}
        if self.settings.tron_api_key:
            headers["TRON-PRO-API-KEY"] = self.settings.tron_api_key.strip()

        client = self._get_http_client()
        try:
            resp = await client.get(url, headers=headers)
            if resp.status_code == 200:
                payload = resp.json()
                data = payload.get("data")
                if data and isinstance(data, list) and len(data) > 0:
                    acc = data[0]
                    balance_sun = int(acc.get("balance", 0))
                    trx_balance = Decimal(balance_sun) / SUN_PER_TRX

                    energy_limit = int(acc.get("energy_limit", 0))
                    energy_used = int(acc.get("energy_used", 0))
                    energy_avail = max(0, energy_limit - energy_used)

                    free_net_limit = int(acc.get("free_net_limit", 0))
                    free_net_used = int(acc.get("free_net_used", 0))
                    net_limit = int(acc.get("net_limit", 0))
                    net_used = int(acc.get("net_used", 0))
                    bw_limit = free_net_limit + net_limit
                    bw_used = free_net_used + net_used
                    bw_avail = max(0, bw_limit - bw_used)

                    return TronAccountResources(
                        address=address,
                        energy_limit=energy_limit,
                        energy_used=energy_used,
                        energy_available=energy_avail,
                        bandwidth_limit=bw_limit,
                        bandwidth_used=bw_used,
                        bandwidth_available=bw_avail,
                        trx_balance=trx_balance,
                    )
        except Exception as exc:
            logger.warning(
                "Failed to fetch Tron account resources for %s: %s", address, exc
            )

        return TronAccountResources(
            address=address,
            energy_limit=0,
            energy_used=0,
            energy_available=0,
            bandwidth_limit=0,
            bandwidth_used=0,
            bandwidth_available=0,
            trx_balance=Decimal("0.000000"),
        )

    async def check_recipient_has_usdt(self, recipient_address: str) -> bool:
        """Check whether recipient account holds TRC-20 USDT to estimate 32k vs 65k energy."""
        if not is_valid_trc20_address(recipient_address):
            return False

        url = (
            f"{self.settings.tron_api_url.rstrip('/')}/v1/accounts/{recipient_address}"
        )
        headers = {"Accept": "application/json"}
        if self.settings.tron_api_key:
            headers["TRON-PRO-API-KEY"] = self.settings.tron_api_key.strip()

        client = self._get_http_client()
        try:
            resp = await client.get(url, headers=headers)
            if resp.status_code == 200:
                payload = resp.json()
                data = payload.get("data")
                if data and isinstance(data, list) and len(data) > 0:
                    acc = data[0]
                    trc20_tokens = acc.get("trc20", [])
                    target_contract = self.settings.tron_usdt_contract
                    for item in trc20_tokens:
                        if isinstance(item, dict) and target_contract in item:
                            balance_str = item[target_contract]
                            if int(balance_str) > 0:
                                return True
        except Exception as exc:
            logger.warning(
                "Failed to query USDT balance for recipient %s: %s",
                recipient_address,
                exc,
            )

        return False

    async def estimate_transfer_energy(self, recipient_address: str) -> int:
        """Return 32,000 Energy if recipient already has USDT, or 65,000 Energy for new accounts."""
        has_usdt = await self.check_recipient_has_usdt(recipient_address)
        return (
            DEFAULT_TRC20_ENERGY_REQUIRED
            if has_usdt
            else DEFAULT_TRC20_ENERGY_NEW_ACCOUNT
        )

    def get_savings_estimate(
        self, energy_amount: int = DEFAULT_TRC20_ENERGY_REQUIRED
    ) -> EnergySavingsCalculation:
        """Calculate TRX burn cost vs Energy rental cost and savings percentage."""
        return calculate_energy_savings(energy_amount)

    async def rent_energy(
        self,
        *,
        recipient_address: str,
        energy_amount: int,
        duration_hours: int | None = None,
    ) -> EnergyRentalOrder:
        """Delegate or rent Tron Energy via configured Fee Station provider (Feee.io or Mock)."""
        if not is_valid_trc20_address(recipient_address):
            raise InvalidPayloadError(f"Invalid Tron address: {recipient_address}")

        duration = duration_hours or self.settings.tron_energy_rental_duration_hours
        provider = self.settings.tron_fee_station_provider.lower().strip()

        if not self.settings.tron_fee_station_enabled or provider == "mock":
            rental_id = f"mock_fee_{uuid4().hex[:12]}"
            cost_sun = energy_amount * DEFAULT_RENTAL_SUN_PER_ENERGY
            cost_trx = Decimal(cost_sun) / SUN_PER_TRX
            order = EnergyRentalOrder(
                rental_id=rental_id,
                provider="mock",
                recipient_address=recipient_address,
                energy_amount=energy_amount,
                duration_hours=duration,
                cost_trx=cost_trx,
                status="delegated",
                tx_hash=f"mock_tx_{uuid4().hex}",
            )
            logger.info(
                "Fee Station [mock]: Delegated %d Energy to %s for %dh (cost: %s TRX)",
                energy_amount,
                recipient_address,
                duration,
                cost_trx,
            )
            return order

        if provider in ("feee_io", "tronify"):
            api_url = f"{self.settings.tron_fee_station_api_url.rstrip('/')}/api/v1/order/create"
            headers: dict[str, str] = {"Content-Type": "application/json"}
            if self.settings.tron_fee_station_api_key:
                headers["Authorization"] = (
                    f"Bearer {self.settings.tron_fee_station_api_key.strip()}"
                )

            body: dict[str, Any] = {
                "receive_address": recipient_address,
                "energy_amount": energy_amount,
                "duration": duration,
            }

            client = self._get_http_client()
            try:
                resp = await client.post(api_url, json=body, headers=headers)
                if resp.status_code in (200, 201):
                    res_json = resp.json()
                    rental_id = str(
                        res_json.get("order_id") or res_json.get("id") or uuid4().hex
                    )
                    cost_trx = Decimal(str(res_json.get("cost_trx", "3.0")))
                    tx_hash = res_json.get("tx_hash")
                    return EnergyRentalOrder(
                        rental_id=rental_id,
                        provider=provider,
                        recipient_address=recipient_address,
                        energy_amount=energy_amount,
                        duration_hours=duration,
                        cost_trx=cost_trx,
                        status="delegated",
                        tx_hash=tx_hash,
                    )
                raise FeeStationError(
                    f"Fee Station provider returned status {resp.status_code}: {resp.text}"
                )
            except Exception as exc:
                logger.error(
                    "Fee Station rental request to %s failed: %s", api_url, exc
                )
                if isinstance(exc, FeeStationError):
                    raise
                raise FeeStationError(f"Failed to rent Tron energy: {exc}") from exc

        raise FeeStationError(f"Unsupported Tron Fee Station provider: {provider}")

    async def ensure_energy_for_payout(
        self,
        *,
        hot_wallet_address: str | None = None,
        recipient_address: str,
    ) -> tuple[bool, EnergyRentalOrder | None]:
        """Pre-flight check: ensure hot wallet has sufficient energy, renting deficit if needed."""
        if not self.settings.tron_fee_station_enabled:
            return True, None

        hot_wallet = hot_wallet_address or self.settings.tron_hot_wallet_address
        if not hot_wallet:
            logger.debug(
                "Fee Station enabled but no tron_hot_wallet_address configured, skipping"
            )
            return True, None

        needed_energy = await self.estimate_transfer_energy(recipient_address)
        resources = await self.get_account_resources(hot_wallet)

        if resources.energy_available >= needed_energy:
            logger.info(
                "Hot wallet %s has sufficient Energy (%d available >= %d needed), skipping rental",
                hot_wallet,
                resources.energy_available,
                needed_energy,
            )
            return True, None

        if self.redis_client is not None:
            active_rental = await self.redis_client.get(
                f"tron:energy:rented:{hot_wallet}"
            )
            if active_rental:
                logger.info(
                    "Hot wallet %s has active recent energy rental %s, skipping duplicate request",
                    hot_wallet,
                    active_rental,
                )
                return True, None

        rental_amount = max(needed_energy, self.settings.tron_energy_min_threshold)
        logger.info(
            "Hot wallet %s deficit (%d < %d): renting %d Energy via Fee Station",
            hot_wallet,
            resources.energy_available,
            needed_energy,
            rental_amount,
        )

        order = await self.rent_energy(
            recipient_address=hot_wallet,
            energy_amount=rental_amount,
            duration_hours=self.settings.tron_energy_rental_duration_hours,
        )

        if self.redis_client is not None:
            await self.redis_client.set(
                f"tron:energy:rented:{hot_wallet}",
                order.rental_id,
                ex=1800,
            )

        return True, order

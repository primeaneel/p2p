"""On-chain TRC-20 USDT Sweeper service collecting deposits from user HD addresses to Hot Wallet."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from p2p_domain.blockchain import is_valid_trc20_address
from p2p_domain.exceptions import InvalidPayloadError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import Settings
from p2p_api.db.models import User
from p2p_api.services.audit import record_audit_log
from p2p_api.services.hd_wallet import derive_user_deposit_private_key
from p2p_api.services.tron_signer import TronSignerService

if TYPE_CHECKING:
    import httpx
    from redis.asyncio import Redis

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SweepActionResult:
    """Outcome of inspecting/sweeping a single user deposit address."""

    user_id: UUID
    deposit_address: str
    action: str  #
    usdt_balance: Decimal
    trx_balance: Decimal
    tx_hash: str | None = None


class TronSweeperService:
    """Monitors HD deposit addresses, tops up TRX gas if needed, and sweeps USDT to Hot Wallet."""

    def __init__(
        self,
        settings: Settings,
        *,
        signer: TronSignerService | None = None,
        http_client: httpx.AsyncClient | None = None,
        redis_client: Redis | None = None,
    ) -> None:
        self.settings = settings
        self.signer = signer or TronSignerService(
            settings, http_client=http_client, redis_client=redis_client
        )

    async def sweep_all_deposits(
        self,
        session: AsyncSession,
    ) -> list[SweepActionResult]:
        """Scan all user HD deposit addresses and sweep USDT balances >= min threshold."""
        hot_wallet = (self.settings.tron_hot_wallet_address or "").strip()
        if not is_valid_trc20_address(hot_wallet):
            raise InvalidPayloadError(
                "Valid P2P_TRON_HOT_WALLET_ADDRESS is required to sweep deposits"
            )
        if not (self.settings.tron_hd_wallet_mnemonic or "").strip():
            raise InvalidPayloadError(
                "P2P_TRON_HD_WALLET_MNEMONIC is required to sweep HD deposit addresses"
            )

        stmt = select(User).where(
            User.deposit_trc20_address.is_not(None),
            User.deposit_account_index.is_not(None),
            User.is_banned.is_(False),
        )
        users = list((await session.execute(stmt)).scalars().all())
        results: list[SweepActionResult] = []

        for user in users:
            address = (user.deposit_trc20_address or "").strip()
            if not address or not is_valid_trc20_address(address):
                continue

            usdt_balance = await self.signer.get_trc20_balance(address)
            trx_balance = await self.signer.get_trx_balance(address)

            if usdt_balance < self.settings.tron_sweeper_min_usdt:
                results.append(
                    SweepActionResult(
                        user_id=user.id,
                        deposit_address=address,
                        action="skipped_below_min",
                        usdt_balance=usdt_balance,
                        trx_balance=trx_balance,
                    )
                )
                continue

            if trx_balance < self.settings.tron_sweeper_min_trx_for_fee:
                hot_priv = (self.settings.tron_hot_wallet_private_key or "").strip()
                if not self.settings.tron_signer_mock and not hot_priv:
                    logger.warning(
                        "Cannot top up TRX gas for %s: hot wallet private key missing",
                        address,
                    )
                    continue
                gas_tx_hash = await self.signer.send_trx(
                    from_private_key_hex=hot_priv,
                    to_address=address,
                    amount_trx=self.settings.tron_sweeper_gas_trx,
                )
                await record_audit_log(
                    session,
                    actor_type="system",
                    actor_id="tron_sweeper",
                    action="tron.sweeper_gas_topup",
                    payload={
                        "user_id": str(user.id),
                        "deposit_address": address,
                        "amount_trx": str(self.settings.tron_sweeper_gas_trx),
                        "tx_hash": gas_tx_hash,
                    },
                )
                await session.commit()
                results.append(
                    SweepActionResult(
                        user_id=user.id,
                        deposit_address=address,
                        action="gas_topup",
                        usdt_balance=usdt_balance,
                        trx_balance=trx_balance,
                        tx_hash=gas_tx_hash,
                    )
                )
                continue

            priv_key = derive_user_deposit_private_key(user, settings=self.settings)
            sweep_tx_hash = await self.signer.send_trc20_usdt(
                from_private_key_hex=priv_key,
                to_address=hot_wallet,
                amount_usdt=usdt_balance,
            )
            await record_audit_log(
                session,
                actor_type="system",
                actor_id="tron_sweeper",
                action="tron.deposit_swept",
                payload={
                    "user_id": str(user.id),
                    "from_address": address,
                    "to_address": hot_wallet,
                    "amount_usdt": str(usdt_balance),
                    "tx_hash": sweep_tx_hash,
                },
            )
            await session.commit()
            results.append(
                SweepActionResult(
                    user_id=user.id,
                    deposit_address=address,
                    action="swept",
                    usdt_balance=usdt_balance,
                    trx_balance=trx_balance,
                    tx_hash=sweep_tx_hash,
                )
            )

        return results

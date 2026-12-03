"""Automated TRC-20 USDT blockchain deposit listener and ledger settlement service."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx
from p2p_domain.blockchain import (
    ParsedTrc20Transfer,
    normalize_tron_address,
    parse_trc20_transfer_event,
)
from p2p_domain.enums import AccountType, OwnerType
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import Settings
from p2p_api.db.models import LedgerEntry, User
from p2p_api.services.audit import record_audit_log
from p2p_api.services.finance_ops import deposit_owner_usdt

LAST_PROCESSED_TIMESTAMP_KEY = "blockchain:tron:last_processed_timestamp"


@dataclass(frozen=True, slots=True)
class ProcessedDepositResult:
    """Outcome of an individual TRC-20 on-chain deposit processing attempt."""

    tx_hash: str
    user_id: UUID
    amount_usdt: Decimal
    to_address: str
    is_credited: bool


def build_deposit_idempotency_key(tx_hash: str, to_address: str) -> str:
    """Format deterministic idempotency key for a confirmed blockchain deposit."""
    return f"trc20_dep:{tx_hash.strip().lower()}:{to_address.strip().lower()}"


def build_trongrid_request_headers(api_key: str | None) -> dict[str, str]:
    """Build HTTP headers including optional TronGrid API key authentication."""
    headers = {"Accept": "application/json"}
    if api_key and api_key.strip():
        headers["TRON-PRO-API-KEY"] = api_key.strip()
    return headers


def resolve_poll_min_timestamp(cached_value: bytes | str | None) -> int:
    """Extract minimum block timestamp integer from Redis cached string."""
    if not cached_value:
        return 0
    try:
        decoded = (
            cached_value.decode("utf-8")
            if isinstance(cached_value, bytes)
            else str(cached_value)
        )
        return int(decoded.strip())
    except ValueError, TypeError:
        return 0


async def load_active_deposit_addresses_map(session: AsyncSession) -> dict[str, User]:
    """Load dictionary mapping normalized Base58 deposit addresses to active users."""
    stmt = select(User).where(
        User.deposit_trc20_address.is_not(None),
        User.is_banned.is_(False),
    )
    users = (await session.execute(stmt)).scalars().all()
    address_map: dict[str, User] = {}
    for user in users:
        if user.deposit_trc20_address:
            normalized = normalize_tron_address(user.deposit_trc20_address)
            address_map[normalized] = user
    return address_map


async def fetch_trc20_contract_events(
    http_client: httpx.AsyncClient,
    *,
    base_url: str,
    contract_address: str,
    api_key: str | None = None,
    min_timestamp: int = 0,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Fetch confirmed Transfer events for TRC-20 contract from TronGrid REST API."""
    url = f"{base_url.rstrip('/')}/v1/contracts/{contract_address}/events"
    params: dict[str, Any] = {
        "event_name": "Transfer",
        "only_confirmed": "true",
        "limit": limit,
        "order_by": "block_timestamp,asc",
    }
    if min_timestamp > 0:
        params["min_timestamp"] = min_timestamp

    headers = build_trongrid_request_headers(api_key)
    response = await http_client.get(url, params=params, headers=headers, timeout=10.0)
    response.raise_for_status()
    payload = response.json()
    data = payload.get("data")
    return list(data) if isinstance(data, list) else []


async def check_deposit_already_processed(
    session: AsyncSession,
    idempotency_key: str,
) -> bool:
    """Check whether a ledger entry with this deposit idempotency key already exists."""
    first_key = f"{idempotency_key}:0"
    stmt = (
        select(LedgerEntry.id).where(LedgerEntry.idempotency_key == first_key).limit(1)
    )
    return (await session.execute(stmt)).scalar_one_or_none() is not None


async def process_single_transfer(
    session: AsyncSession,
    *,
    transfer: ParsedTrc20Transfer,
    user: User,
) -> ProcessedDepositResult:
    """Credit verified transfer into user account and record blockchain audit entry."""
    idempotency_key = build_deposit_idempotency_key(
        transfer.tx_hash, transfer.to_address
    )
    already_processed = await check_deposit_already_processed(session, idempotency_key)
    if already_processed:
        return ProcessedDepositResult(
            tx_hash=transfer.tx_hash,
            user_id=user.id,
            amount_usdt=transfer.amount_usdt,
            to_address=transfer.to_address,
            is_credited=False,
        )

    try:
        await deposit_owner_usdt(
            session,
            owner_type=OwnerType.USER,
            owner_id=user.id,
            amount_usdt=transfer.amount_usdt,
            account_type=AccountType.USER_AVAILABLE,
            idempotency_key=idempotency_key,
        )
        is_credited = True
    except Exception:
        is_credited = False

    audit_payload = {
        "tx_hash": transfer.tx_hash,
        "from_address": transfer.from_address,
        "to_address": transfer.to_address,
        "amount_usdt": str(transfer.amount_usdt),
        "block_timestamp": transfer.block_timestamp,
        "user_id": str(user.id),
        "is_credited": is_credited,
    }
    await record_audit_log(
        session,
        actor_type=OwnerType.PLATFORM.value,
        actor_id=str(user.id),
        action="blockchain.trc20_deposit_received",
        payload=audit_payload,
    )
    await session.commit()

    return ProcessedDepositResult(
        tx_hash=transfer.tx_hash,
        user_id=user.id,
        amount_usdt=transfer.amount_usdt,
        to_address=transfer.to_address,
        is_credited=is_credited,
    )


class TronDepositListener:
    """Service orchestrating TRC-20 deposit detection, user matching, and ledger crediting."""

    def __init__(self, settings: Settings, redis_client: Redis) -> None:
        self._settings = settings
        self._redis = redis_client

    async def get_last_processed_timestamp(self) -> int:
        """Fetch high-water mark timestamp from Redis store."""
        raw = await self._redis.get(LAST_PROCESSED_TIMESTAMP_KEY)
        return resolve_poll_min_timestamp(raw)

    async def update_last_processed_timestamp(self, timestamp: int) -> None:
        """Save advanced high-water mark timestamp to Redis store."""
        await self._redis.set(LAST_PROCESSED_TIMESTAMP_KEY, str(timestamp))

    async def poll_and_process(
        self,
        session: AsyncSession,
        *,
        http_client: httpx.AsyncClient | None = None,
        custom_min_timestamp: int | None = None,
    ) -> list[ProcessedDepositResult]:
        """Poll Tron network for new TRC-20 transfers and credit balances of matching users."""
        address_map = await load_active_deposit_addresses_map(session)
        if not address_map:
            return []

        min_timestamp = (
            custom_min_timestamp
            if custom_min_timestamp is not None
            else await self.get_last_processed_timestamp()
        )

        contract_address = self._settings.tron_usdt_contract
        if not contract_address:
            return []

        close_client = False
        client = http_client
        if client is None:
            client = httpx.AsyncClient()
            close_client = True

        try:
            raw_events = await fetch_trc20_contract_events(
                client,
                base_url=self._settings.tron_api_url,
                contract_address=contract_address,
                api_key=self._settings.tron_api_key,
                min_timestamp=min_timestamp,
            )
        finally:
            if close_client:
                await client.aclose()

        results: list[ProcessedDepositResult] = []
        max_seen_timestamp = min_timestamp

        for raw_event in raw_events:
            transfer = parse_trc20_transfer_event(raw_event)
            if transfer is None:
                continue

            if transfer.block_timestamp > max_seen_timestamp:
                max_seen_timestamp = transfer.block_timestamp

            normalized_recipient = normalize_tron_address(transfer.to_address)
            matched_user = address_map.get(normalized_recipient)
            if matched_user is None:
                continue

            result = await process_single_transfer(
                session,
                transfer=transfer,
                user=matched_user,
            )
            results.append(result)

        if max_seen_timestamp > min_timestamp:
            await self.update_last_processed_timestamp(max_seen_timestamp + 1)

        return results

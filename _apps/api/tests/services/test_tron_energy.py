"""Tests for Tron Energy Optimization & Fee Station service and admin endpoints."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import AsyncMock

import fakeredis
import httpx
import pytest
from p2p_api.core.config import Settings
from p2p_api.services.tron_energy import TronAccountResources, TronFeeStationService
from p2p_domain.exceptions import FeeStationError, InvalidPayloadError

TEST_HOT_WALLET = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
TEST_RECIPIENT = "TYtvPWXnVi9hjoH7PVddXjUdDWW9XzabPn"


@pytest.mark.anyio
async def test_get_account_resources_success() -> None:
    """Querying account resources parses energy, bandwidth, and TRX balance."""
    mock_response = httpx.Response(
        200,
        json={
            "data": [
                {
                    "balance": 50_000_000,  # 50 TRX
                    "energy_limit": 64_000,
                    "energy_used": 14_000,
                    "free_net_limit": 600,
                    "free_net_used": 100,
                    "net_limit": 1000,
                    "net_used": 200,
                }
            ]
        },
        request=httpx.Request(
            "GET", "https://api.trongrid.io/v1/accounts/" + TEST_HOT_WALLET
        ),
    )
    mock_client = AsyncMock(spec=httpx.AsyncClient)
    mock_client.get = AsyncMock(return_value=mock_response)

    service = TronFeeStationService(Settings(), http_client=mock_client)
    res = await service.get_account_resources(TEST_HOT_WALLET)

    assert isinstance(res, TronAccountResources)
    assert res.address == TEST_HOT_WALLET
    assert res.trx_balance == Decimal("50.000000")
    assert res.energy_limit == 64_000
    assert res.energy_used == 14_000
    assert res.energy_available == 50_000
    assert res.bandwidth_available == 1300


@pytest.mark.anyio
async def test_get_account_resources_invalid_address() -> None:
    """Invalid Tron address raises InvalidPayloadError."""
    service = TronFeeStationService(Settings())
    with pytest.raises(InvalidPayloadError):
        await service.get_account_resources("not_a_tron_address")


@pytest.mark.anyio
async def test_estimate_transfer_energy_recipient_with_usdt() -> None:
    """Recipient with existing USDT balance requires standard 32,000 Energy."""
    mock_response = httpx.Response(
        200,
        json={
            "data": [
                {
                    "trc20": [
                        {"TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t": "100000000"}  # 100 USDT
                    ]
                }
            ]
        },
        request=httpx.Request("GET", "https://api.trongrid.io"),
    )
    mock_client = AsyncMock(spec=httpx.AsyncClient)
    mock_client.get = AsyncMock(return_value=mock_response)

    service = TronFeeStationService(Settings(), http_client=mock_client)
    needed = await service.estimate_transfer_energy(TEST_RECIPIENT)
    assert needed == 32_000


@pytest.mark.anyio
async def test_estimate_transfer_energy_new_account() -> None:
    """Recipient without existing USDT balance requires 65,000 Energy."""
    mock_response = httpx.Response(
        200,
        json={"data": [{"trc20": []}]},
        request=httpx.Request("GET", "https://api.trongrid.io"),
    )
    mock_client = AsyncMock(spec=httpx.AsyncClient)
    mock_client.get = AsyncMock(return_value=mock_response)

    service = TronFeeStationService(Settings(), http_client=mock_client)
    needed = await service.estimate_transfer_energy(TEST_RECIPIENT)
    assert needed == 65_000


@pytest.mark.anyio
async def test_rent_energy_mock_provider() -> None:
    """Mock provider returns instant active delegation."""
    service = TronFeeStationService(
        Settings(
            tron_fee_station_enabled=True,
            tron_fee_station_provider="mock",
        )
    )
    order = await service.rent_energy(
        recipient_address=TEST_HOT_WALLET,
        energy_amount=32_000,
        duration_hours=1,
    )
    assert order.provider == "mock"
    assert order.recipient_address == TEST_HOT_WALLET
    assert order.energy_amount == 32_000
    assert order.cost_trx == Decimal("2.56")  # 32000 * 80 / 10^6
    assert order.status == "delegated"


@pytest.mark.anyio
async def test_rent_energy_feee_io_provider_success() -> None:
    """Feee.io provider sends HTTP POST request and parses delegation result."""
    mock_response = httpx.Response(
        200,
        json={
            "order_id": "feee_order_999",
            "cost_trx": "2.800000",
            "tx_hash": "tx_feee_abc123",
        },
        request=httpx.Request("POST", "https://api.feee.io/api/v1/order/create"),
    )
    mock_client = AsyncMock(spec=httpx.AsyncClient)
    mock_client.post = AsyncMock(return_value=mock_response)

    service = TronFeeStationService(
        Settings(
            tron_fee_station_enabled=True,
            tron_fee_station_provider="feee_io",
            tron_fee_station_api_key="test-key",
        ),
        http_client=mock_client,
    )
    order = await service.rent_energy(
        recipient_address=TEST_HOT_WALLET,
        energy_amount=32_000,
        duration_hours=1,
    )
    assert order.rental_id == "feee_order_999"
    assert order.provider == "feee_io"
    assert order.cost_trx == Decimal("2.800000")
    assert order.tx_hash == "tx_feee_abc123"


@pytest.mark.anyio
async def test_rent_energy_feee_io_failure_raises_error() -> None:
    """Feee.io failure raises FeeStationError."""
    mock_response = httpx.Response(
        500,
        text="Internal Server Error",
        request=httpx.Request("POST", "https://api.feee.io/api/v1/order/create"),
    )
    mock_client = AsyncMock(spec=httpx.AsyncClient)
    mock_client.post = AsyncMock(return_value=mock_response)

    service = TronFeeStationService(
        Settings(
            tron_fee_station_enabled=True,
            tron_fee_station_provider="feee_io",
        ),
        http_client=mock_client,
    )
    with pytest.raises(FeeStationError):
        await service.rent_energy(
            recipient_address=TEST_HOT_WALLET,
            energy_amount=32_000,
        )


@pytest.mark.anyio
async def test_ensure_energy_for_payout_with_sufficient_energy() -> None:
    """When hot wallet has enough available energy, no rental order is placed."""
    service = TronFeeStationService(
        Settings(
            tron_fee_station_enabled=True,
            tron_hot_wallet_address=TEST_HOT_WALLET,
        )
    )
    service.estimate_transfer_energy = AsyncMock(return_value=32_000)
    service.get_account_resources = AsyncMock(
        return_value=TronAccountResources(
            address=TEST_HOT_WALLET,
            energy_limit=100_000,
            energy_used=20_000,
            energy_available=80_000,  # 80k > 32k
            bandwidth_limit=1000,
            bandwidth_used=0,
            bandwidth_available=1000,
            trx_balance=Decimal("100.0"),
        )
    )
    service.rent_energy = AsyncMock()

    ok, order = await service.ensure_energy_for_payout(
        hot_wallet_address=TEST_HOT_WALLET,
        recipient_address=TEST_RECIPIENT,
    )
    assert ok is True
    assert order is None
    service.rent_energy.assert_not_called()


@pytest.mark.anyio
async def test_ensure_energy_for_payout_with_energy_deficit_triggers_rental() -> None:
    """When hot wallet energy is below requirement, Fee Station rents required energy."""
    fake_redis = fakeredis.FakeAsyncRedis(decode_responses=True)
    service = TronFeeStationService(
        Settings(
            tron_fee_station_enabled=True,
            tron_hot_wallet_address=TEST_HOT_WALLET,
            tron_fee_station_provider="mock",
        ),
        redis_client=fake_redis,
    )
    service.estimate_transfer_energy = AsyncMock(return_value=32_000)
    service.get_account_resources = AsyncMock(
        return_value=TronAccountResources(
            address=TEST_HOT_WALLET,
            energy_limit=10_000,
            energy_used=10_000,
            energy_available=0,  # 0 < 32k
            bandwidth_limit=1000,
            bandwidth_used=0,
            bandwidth_available=1000,
            trx_balance=Decimal("10.0"),
        )
    )

    ok, order = await service.ensure_energy_for_payout(
        hot_wallet_address=TEST_HOT_WALLET,
        recipient_address=TEST_RECIPIENT,
    )
    assert ok is True
    assert order is not None
    assert order.energy_amount == 32_000

    # Redis debouncing prevents duplicate burst rental
    ok2, order2 = await service.ensure_energy_for_payout(
        hot_wallet_address=TEST_HOT_WALLET,
        recipient_address=TEST_RECIPIENT,
    )
    assert ok2 is True
    assert order2 is None  # Skipped due to recent active rental

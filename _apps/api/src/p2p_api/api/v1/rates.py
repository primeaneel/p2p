"""Exchange rates API v1 endpoints."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter

from p2p_api.api.deps import RedisDep, SettingsDep
from p2p_api.api.schemas import UsdtRubRateResponse
from p2p_api.services.rate_provider import RateProvider

router = APIRouter(prefix="/v1/rates", tags=["rates"])


@router.get("/usdt-rub", response_model=UsdtRubRateResponse)
async def get_usdt_rub_rate(
    redis_client: RedisDep,
    settings: SettingsDep,
) -> UsdtRubRateResponse:
    """Return the current reference USDT/RUB exchange rate."""
    provider = RateProvider(settings, redis_client)
    rate = await provider.get_usdt_rub_rate()
    return UsdtRubRateResponse(
        pair="USDT/RUB",
        rate=f"{rate:.6f}",
        updated_at=datetime.now(UTC),
    )

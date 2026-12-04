"""Exchange rate API response schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class UsdtRubRateResponse(BaseModel):
    """Current reference USDT/RUB exchange rate."""

    pair: str = "USDT/RUB"
    rate: str
    updated_at: datetime

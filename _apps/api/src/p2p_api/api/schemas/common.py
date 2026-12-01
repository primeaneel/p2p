"""Common types, validators, error envelopes, and health probe schemas."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, Field


def _parse_strict_decimal_string(value: Any) -> Decimal:
    """Reject JSON float/bool literals; accept only string or Decimal values."""
    if isinstance(value, bool | float | int):
        raise ValueError("Monetary amount must be provided as a string, not a number")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            raise ValueError("Monetary amount string cannot be empty")
        try:
            return Decimal(stripped)
        except InvalidOperation as exc:
            raise ValueError("Invalid decimal format") from exc
    raise ValueError("Monetary amount must be a string")


StrictAmountRub = Annotated[Decimal, BeforeValidator(_parse_strict_decimal_string)]
StrictDecimal = Annotated[Decimal, BeforeValidator(_parse_strict_decimal_string)]


class ErrorDetail(BaseModel):
    code: str
    message: str
    trace_id: str | None = None


class ErrorEnvelope(BaseModel):
    error: ErrorDetail


class HealthResponse(BaseModel):
    status: str
    checks: dict[str, str] = Field(default_factory=dict)

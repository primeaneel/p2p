"""JWT authentication endpoints for Trader and Merchant login (access + refresh tokens)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Header
from p2p_domain.exceptions import UnauthorizedError
from p2p_domain.security import (
    create_jwt_token,
    decode_jwt_token,
    verify_password,
)
from sqlalchemy import select

from p2p_api.api.deps import DbSessionDep, SettingsDep
from p2p_api.api.schemas import TokenRequest, TokenResponse
from p2p_api.core.config import Settings
from p2p_api.db.models import Merchant, Trader

router = APIRouter(prefix="/v1/auth", tags=["auth"])


async def _issue_tokens(
    subject: str,
    role: str,
    settings: Settings,
) -> TokenResponse:
    """Build access + refresh JWT pair for an authenticated subject."""
    access_payload = {"sub": subject, "role": role, "type": "access"}
    refresh_payload = {"sub": subject, "role": role, "type": "refresh"}
    access_token = create_jwt_token(
        access_payload,
        settings.jwt_secret_key,
        expires_in_seconds=settings.jwt_access_token_expires_seconds,
    )
    refresh_token = create_jwt_token(
        refresh_payload,
        settings.jwt_secret_key,
        expires_in_seconds=settings.jwt_refresh_token_expires_seconds,
    )
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=settings.jwt_access_token_expires_seconds,
    )


@router.post("/token/trader", response_model=TokenResponse)
async def trader_login(
    body: TokenRequest,
    session: DbSessionDep,
    settings: SettingsDep,
) -> TokenResponse:
    """Authenticate a trader by API key + password and return JWT access/refresh tokens."""
    stmt = select(Trader).where(
        Trader.api_key == body.api_key,
        Trader.is_banned.is_(False),
    )
    trader = (await session.execute(stmt)).scalar_one_or_none()
    if trader is None:
        raise UnauthorizedError("Invalid trader credentials")

    trader_pwd = getattr(trader, "password_hash", None)
    if trader_pwd and not verify_password(body.password, str(trader_pwd)):
        raise UnauthorizedError("Invalid trader credentials")

    return await _issue_tokens(str(trader.id), "trader", settings)


@router.post("/token/merchant", response_model=TokenResponse)
async def merchant_login(
    body: TokenRequest,
    session: DbSessionDep,
    settings: SettingsDep,
) -> TokenResponse:
    """Authenticate a merchant by API key + password and return JWT access/refresh tokens."""
    stmt = select(Merchant).where(
        Merchant.api_key == body.api_key,
        Merchant.is_active.is_(True),
    )
    merchant = (await session.execute(stmt)).scalar_one_or_none()
    if merchant is None:
        raise UnauthorizedError("Invalid merchant credentials")

    merchant_pwd = getattr(merchant, "password_hash", None)
    if merchant_pwd and not verify_password(body.password, str(merchant_pwd)):
        raise UnauthorizedError("Invalid merchant credentials")

    return await _issue_tokens(str(merchant.id), "merchant", settings)


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(
    settings: SettingsDep,
    x_refresh_token: Annotated[str | None, Header(alias="X-Refresh-Token")] = None,
) -> TokenResponse:
    """Exchange a valid refresh token for a new access + refresh token pair."""
    if not x_refresh_token:
        raise UnauthorizedError("Missing X-Refresh-Token header")
    try:
        claims: dict[str, Any] = decode_jwt_token(
            x_refresh_token, settings.jwt_secret_key
        )
    except Exception as exc:
        raise UnauthorizedError("Invalid or expired refresh token") from exc

    if claims.get("type") != "refresh":
        raise UnauthorizedError("Token is not a refresh token")

    subject = str(claims.get("sub", ""))
    role = str(claims.get("role", ""))
    return await _issue_tokens(subject, role, settings)

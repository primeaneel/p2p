"""FastAPI dependencies for DB, Redis, and HMAC-SHA256 merchant authentication."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, Request
from p2p_domain.enums import UserRole
from p2p_domain.exceptions import ForbiddenError, UnauthorizedError
from p2p_domain.security import decode_jwt_token, verify_hmac_signature
from p2p_observability.logging import bind_log_context
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import Settings, get_settings
from p2p_api.db.models import Merchant, Trader, User
from p2p_api.db.redis import get_redis_client
from p2p_api.db.session import get_db_session


@dataclass(frozen=True, slots=True)
class AuthenticatedRequest:
    """Verified merchant context paired with raw request bytes."""

    merchant: Merchant
    raw_body: bytes


async def get_request_settings(request: Request) -> Settings:
    """Return application settings bound to app.state, falling back to env settings."""
    app_settings: Settings | None = getattr(request.app.state, "settings", None)
    return app_settings or get_settings()


async def get_redis() -> Redis:
    """Dependency providing the async Redis client."""
    return get_redis_client()


async def authenticate_merchant(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    x_api_key: Annotated[str | None, Header(alias="X-Api-Key")] = None,
    x_signature: Annotated[str | None, Header(alias="X-Signature")] = None,
) -> AuthenticatedRequest:
    """Verify X-Api-Key and HMAC-SHA256 X-Signature against raw request bytes BEFORE JSON parsing."""
    raw_body = await request.body()

    if not x_api_key or not x_signature:
        raise UnauthorizedError("Missing X-Api-Key or X-Signature header")

    stmt = select(Merchant).where(
        Merchant.api_key == x_api_key,
        Merchant.is_active.is_(True),
    )
    merchant = (await session.execute(stmt)).scalar_one_or_none()
    if merchant is None:
        raise UnauthorizedError()

    if not verify_hmac_signature(
        secret=merchant.api_secret,
        raw_body=raw_body,
        provided_signature=x_signature,
    ):
        raise UnauthorizedError()

    bind_log_context(merchant_id=str(merchant.id))
    return AuthenticatedRequest(merchant=merchant, raw_body=raw_body)


async def authenticate_current_user(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_request_settings)],
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> User:
    """Authenticate request using Bearer JWT access token and return active User."""
    if not authorization or not authorization.startswith("Bearer "):
        raise UnauthorizedError("Missing or invalid Authorization Bearer header")

    token = authorization.removeprefix("Bearer ").strip()
    try:
        claims = decode_jwt_token(token, settings.jwt_secret_key)
    except Exception as exc:
        raise UnauthorizedError("Invalid or expired JWT token") from exc

    sub = claims.get("sub")
    if not sub:
        raise UnauthorizedError("Token subject is missing")

    try:
        user_uuid = UUID(str(sub))
    except ValueError as exc:
        raise UnauthorizedError("Invalid user ID in token") from exc

    stmt = select(User).where(User.id == user_uuid, User.is_banned.is_(False))
    user = (await session.execute(stmt)).scalar_one_or_none()
    if user is None:
        raise UnauthorizedError("User not found or banned")

    bind_log_context(user_id=str(user.id), role=user.role)
    return user


async def authenticate_trader(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_request_settings)],
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    x_trader_key: Annotated[str | None, Header(alias="X-Trader-Key")] = None,
) -> Trader:
    """Authenticate an active, non-banned trader via Bearer JWT or X-Trader-Key."""
    if authorization and authorization.startswith("Bearer "):
        token = authorization.removeprefix("Bearer ").strip()
        try:
            claims = decode_jwt_token(token, settings.jwt_secret_key)
            sub = claims.get("sub")
            if sub:
                trader_uuid = UUID(str(sub))
                stmt = select(Trader).where(
                    Trader.id == trader_uuid,
                    Trader.is_banned.is_(False),
                )
                trader = (await session.execute(stmt)).scalar_one_or_none()
                if trader is not None:
                    bind_log_context(trader_id=str(trader.id))
                    return trader
        except Exception:
            pass

    if not x_trader_key:
        raise UnauthorizedError("Missing X-Trader-Key or Authorization Bearer header")

    stmt = select(Trader).where(
        Trader.api_key == x_trader_key,
        Trader.is_banned.is_(False),
    )
    trader = (await session.execute(stmt)).scalar_one_or_none()
    if trader is None:
        raise UnauthorizedError("Invalid or banned trader credentials")

    bind_log_context(trader_id=str(trader.id))
    return trader


async def authenticate_admin(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_request_settings)],
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    x_admin_token: Annotated[str | None, Header(alias="X-Admin-Token")] = None,
) -> User:
    """Authenticate admin/arbiter requests via Bearer JWT token with admin role."""
    token: str | None = None
    if authorization and authorization.startswith("Bearer "):
        token = authorization.removeprefix("Bearer ").strip()
    elif x_admin_token:
        token = x_admin_token.strip()

    if not token:
        raise UnauthorizedError("Missing Authorization Bearer header")

    try:
        claims = decode_jwt_token(token, settings.jwt_secret_key)
    except Exception as exc:
        raise UnauthorizedError("Invalid or expired JWT token") from exc

    if claims.get("role") != UserRole.ADMIN.value:
        raise ForbiddenError("Admin privileges required")

    sub = claims.get("sub")
    if not sub:
        raise UnauthorizedError("Token subject is missing")

    try:
        user_uuid = UUID(str(sub))
    except ValueError as exc:
        raise UnauthorizedError("Invalid admin user ID in token") from exc

    stmt = select(User).where(User.id == user_uuid, User.is_banned.is_(False))
    user = (await session.execute(stmt)).scalar_one_or_none()
    if user is None or user.role != UserRole.ADMIN.value:
        raise UnauthorizedError("Admin user not found, banned, or role mismatch")

    bind_log_context(user_id=str(user.id), role="admin")
    return user


SettingsDep = Annotated[Settings, Depends(get_request_settings)]
DbSessionDep = Annotated[AsyncSession, Depends(get_db_session)]
RedisDep = Annotated[Redis, Depends(get_redis)]
AuthMerchantDep = Annotated[AuthenticatedRequest, Depends(authenticate_merchant)]
AuthUserDep = Annotated[User, Depends(authenticate_current_user)]
AuthTraderDep = Annotated[Trader, Depends(authenticate_trader)]
AuthAdminDep = Annotated[User, Depends(authenticate_admin)]

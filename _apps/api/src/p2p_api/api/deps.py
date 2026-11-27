"""FastAPI dependencies for DB, Redis, and HMAC-SHA256 merchant authentication."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, Request
from p2p_domain.exceptions import UnauthorizedError
from p2p_domain.security import verify_hmac_signature
from p2p_observability.logging import bind_log_context
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import Settings, get_settings
from p2p_api.db.models import Merchant
from p2p_api.db.redis import get_redis_client
from p2p_api.db.session import get_db_session


@dataclass(frozen=True, slots=True)
class AuthenticatedRequest:
    """Verified merchant context paired with raw request bytes."""

    merchant: Merchant
    raw_body: bytes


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


SettingsDep = Annotated[Settings, Depends(get_settings)]
DbSessionDep = Annotated[AsyncSession, Depends(get_db_session)]
RedisDep = Annotated[Redis, Depends(get_redis)]
AuthMerchantDep = Annotated[AuthenticatedRequest, Depends(authenticate_merchant)]

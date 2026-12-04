"""JWT authentication endpoints for Users and Traders."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, status
from p2p_domain.enums import UserRole
from p2p_domain.exceptions import ConflictError, InvalidPayloadError, UnauthorizedError
from p2p_domain.security import (
    create_jwt_token,
    decode_jwt_token,
    hash_password,
    validate_telegram_oauth_data,
    validate_telegram_webapp_data,
    verify_password,
    verify_totp,
)
from sqlalchemy import select

from p2p_api.api.deps import AuthUserDep, DbSessionDep, SettingsDep
from p2p_api.api.schemas import (
    AuthLoginRequest,
    AuthRegisterRequest,
    TelegramConfigResponse,
    TelegramOAuthRequest,
    TokenRequest,
    TokenResponse,
    UserResponse,
    Verify2FARequest,
    Verify2FAResponse,
)
from p2p_api.core.config import Settings
from p2p_api.core.rate_limit import (
    check_2fa_rate_limit,
    check_login_rate_limit,
    check_telegram_auth_rate_limit,
)
from p2p_api.db.models import Trader, User

router = APIRouter(prefix="/v1/auth", tags=["auth"])


def _to_user_response(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        telegram_id=user.telegram_id,
        telegram_username=user.telegram_username,
        role=user.role,
        is_banned=user.is_banned,
    )


async def _issue_tokens(
    subject: str,
    role: str,
    settings: Settings,
    user: User | None = None,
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
    user_resp = _to_user_response(user) if user is not None else None
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=settings.jwt_access_token_expires_seconds,
        user=user_resp,
    )


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_user(
    body: AuthRegisterRequest,
    session: DbSessionDep,
    settings: SettingsDep,
) -> TokenResponse:
    """Register a new user via Telegram WebApp initData or direct credentials."""
    telegram_id: int | None = body.telegram_id
    telegram_username: str | None = body.telegram_username

    if body.init_data:
        bot_token = settings.telegram_bot_token or ""
        valid, tg_user = validate_telegram_webapp_data(body.init_data, bot_token)
        if not valid and bot_token:
            raise UnauthorizedError("Invalid Telegram WebApp initData signature")
        if tg_user:
            telegram_id = tg_user.get("id")
            telegram_username = tg_user.get("username")

    if telegram_id is not None:
        stmt = select(User).where(User.telegram_id == telegram_id)
        existing = (await session.execute(stmt)).scalar_one_or_none()
        if existing:
            raise ConflictError(
                f"User with telegram_id {telegram_id} already registered"
            )

    pwd_hash = hash_password(body.password) if body.password else None
    user = User(
        telegram_id=telegram_id,
        telegram_username=telegram_username,
        role=body.role if body.role in ("user", "trader") else "user",
        password_hash=pwd_hash,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)

    return await _issue_tokens(str(user.id), user.role, settings=settings, user=user)


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[Depends(check_login_rate_limit)],
)
async def login_user(
    body: AuthLoginRequest,
    session: DbSessionDep,
    settings: SettingsDep,
) -> TokenResponse:
    """Authenticate an existing user via Telegram WebApp initData, telegram_id, or username/password."""
    telegram_id: int | None = body.telegram_id
    username: str | None = body.username

    if body.init_data:
        bot_token = settings.telegram_bot_token or ""
        valid, tg_user = validate_telegram_webapp_data(body.init_data, bot_token)
        if not valid and bot_token:
            raise UnauthorizedError("Invalid Telegram WebApp initData signature")
        if tg_user:
            telegram_id = tg_user.get("id")

    if telegram_id is None and not username:
        raise InvalidPayloadError("telegram_id, username, or init_data is required")

    stmt = select(User)
    if telegram_id is not None:
        stmt = stmt.where(User.telegram_id == telegram_id)
    else:
        stmt = stmt.where(User.telegram_username == username)

    user = (await session.execute(stmt)).scalar_one_or_none()
    if user is None:
        raise UnauthorizedError("User not registered")

    if user.is_banned:
        raise UnauthorizedError("User is banned")

    if user.password_hash and (
        not body.password or not verify_password(body.password, user.password_hash)
    ):
        raise UnauthorizedError("Invalid password")

    return await _issue_tokens(str(user.id), user.role, settings=settings, user=user)


@router.get(
    "/telegram/config",
    response_model=TelegramConfigResponse,
)
async def get_telegram_config(
    settings: SettingsDep,
) -> TelegramConfigResponse:
    """Return public numeric Telegram bot ID for OAuth redirect flow."""
    token = (settings.telegram_bot_token or "").strip()
    bot_id: str | None = None
    if ":" in token:
        prefix = token.split(":", 1)[0].strip()
        if prefix.isdigit():
            bot_id = prefix
    return TelegramConfigResponse(bot_id=bot_id)


@router.post(
    "/telegram/oauth",
    response_model=TokenResponse,
    dependencies=[Depends(check_telegram_auth_rate_limit)],
)
async def telegram_oauth_login(
    body: TelegramOAuthRequest,
    session: DbSessionDep,
    settings: SettingsDep,
) -> TokenResponse:
    """Authenticate or register a user via Telegram Login Widget (OAuth)."""
    bot_token = settings.telegram_bot_token or ""
    data = body.model_dump()
    valid, _ = validate_telegram_oauth_data(data, bot_token)
    if not valid and bot_token:
        raise UnauthorizedError("Invalid Telegram OAuth signature")

    telegram_id = body.id
    stmt = select(User).where(User.telegram_id == telegram_id)
    user = (await session.execute(stmt)).scalar_one_or_none()

    if user is None:
        user = User(
            telegram_id=telegram_id,
            telegram_username=body.username,
            role=UserRole.USER.value,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
    else:
        if user.is_banned:
            raise UnauthorizedError("User is banned")
        if body.username and user.telegram_username != body.username:
            user.telegram_username = body.username
            await session.commit()
            await session.refresh(user)

    return await _issue_tokens(str(user.id), user.role, settings=settings, user=user)


@router.get(
    "/telegram/callback",
    response_model=TokenResponse,
    dependencies=[Depends(check_telegram_auth_rate_limit)],
)
async def telegram_oauth_callback(
    id: int,
    auth_date: int,
    hash: str,
    session: DbSessionDep,
    settings: SettingsDep,
    first_name: str | None = None,
    last_name: str | None = None,
    username: str | None = None,
    photo_url: str | None = None,
) -> TokenResponse:
    """Handle Telegram Login Widget OAuth redirect callback."""
    payload: dict[str, Any] = {
        "id": id,
        "auth_date": auth_date,
        "hash": hash,
    }
    if first_name is not None:
        payload["first_name"] = first_name
    if last_name is not None:
        payload["last_name"] = last_name
    if username is not None:
        payload["username"] = username
    if photo_url is not None:
        payload["photo_url"] = photo_url

    req = TelegramOAuthRequest(**payload)
    return await telegram_oauth_login(req, session=session, settings=settings)


@router.post(
    "/2fa/verify",
    response_model=Verify2FAResponse,
    dependencies=[Depends(check_2fa_rate_limit)],
)
async def verify_user_2fa(
    body: Verify2FARequest,
    user: AuthUserDep,
) -> Verify2FAResponse:
    """Verify 2FA TOTP code for the currently authenticated user."""
    if not user.totp_secret:
        raise InvalidPayloadError("2FA is not enabled for this user")

    is_valid = verify_totp(user.totp_secret, body.totp_code.strip())
    if not is_valid:
        raise UnauthorizedError("Invalid 2FA TOTP code")

    return Verify2FAResponse(valid=True)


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

    return await _issue_tokens(str(trader.id), "trader", settings=settings)


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(
    session: DbSessionDep,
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

    user: User | None = None
    try:
        user_uuid = UUID(subject)
        user = (
            await session.execute(
                select(User).where(User.id == user_uuid, User.is_banned.is_(False))
            )
        ).scalar_one_or_none()
    except Exception:
        user = None

    return await _issue_tokens(subject, role, settings=settings, user=user)

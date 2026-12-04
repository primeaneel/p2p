"""Authentication, Telegram OAuth, and 2FA request/response schemas."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel


class UserResponse(BaseModel):
    id: UUID
    telegram_id: int | None = None
    telegram_username: str | None = None
    role: str = "user"
    is_banned: bool = False


class AuthRegisterRequest(BaseModel):
    init_data: str | None = None
    telegram_id: int | None = None
    telegram_username: str | None = None
    role: str = "user"
    password: str | None = None


class AuthLoginRequest(BaseModel):
    init_data: str | None = None
    telegram_id: int | None = None
    username: str | None = None
    password: str | None = None


class TelegramOAuthRequest(BaseModel):
    id: int
    first_name: str | None = None
    last_name: str | None = None
    username: str | None = None
    photo_url: str | None = None
    auth_date: int
    hash: str


class Verify2FARequest(BaseModel):
    totp_code: str


class Verify2FAResponse(BaseModel):
    valid: bool


class TokenRequest(BaseModel):
    api_key: str
    password: str = ""


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse | None = None


class TelegramConfigResponse(BaseModel):
    """Public Telegram OAuth configuration (numeric bot ID only, never exposing secret token)."""

    bot_id: str | None = None

"""Application configuration via pydantic-settings."""

from decimal import Decimal
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the P2P Processing API and Celery workers."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="P2P_",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "p2p-api"
    environment: str = "local"
    debug: bool = False
    log_level: str = "INFO"
    admin_api_key: str = "adm_dev_secret_change_me"

    # PostgreSQL (SQLAlchemy + asyncpg)
    database_url: str = "postgresql+asyncpg://p2p:p2p@localhost:5432/p2p"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_echo: bool = False

    # Redis & Celery
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"
    redis_lock_ttl_ms: int = 10_000

    # OpenTelemetry
    otel_enabled: bool = True
    otel_service_name: str = "p2p-api"
    otel_exporter_otlp_endpoint: str = "http://localhost:4317"

    # Order lifecycle & SLA timers ([MVP])
    order_ttl_seconds: int = 600
    qr_min_remaining_ttl_seconds: int = 120
    awaiting_receipt_buffer_seconds: int = 300
    on_hold_timeout_seconds: int = 3600
    trader_max_cancels_per_hour: int = 3
    trader_consecutive_skips_limit: int = 3

    # Rate provider & unit economics
    rate_provider_url: str | None = None
    rate_provider_timeout_seconds: float = 3.0
    rate_cache_ttl_seconds: int = 30
    default_exchange_rate: Decimal = Field(default=Decimal("90.000000"))
    default_platform_spread: Decimal = Field(default=Decimal("2.500000"))

    min_withdrawal_usdt: Decimal = Field(default=Decimal("50.000000"))
    default_network_fee_usdt: Decimal = Field(default=Decimal("1.500000"))
    starter_min_order_rub: Decimal = Field(default=Decimal("1000.00"))
    starter_max_order_rub: Decimal = Field(default=Decimal("15000.00"))
    trader_min_available_usdt: Decimal = Field(default=Decimal("15.000000"))
    trader_withdrawal_cooldown_hours: int = 24
    whitelist_unlock_delay_hours: int = 24
    insurance_lock_days: int = 5

    # Telegram notifications ([MVP] §4.2)
    telegram_bot_token: str | None = None
    telegram_api_url: str = "http://localhost:8088/v1/telegram"

    # Webhooks & S3/MinIO receipt storage
    webhook_timeout_seconds: float = 5.0
    s3_endpoint_url: str = "http://localhost:9000"
    s3_public_endpoint_url: str | None = None
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"
    s3_bucket_receipts: str = "p2p-receipts"
    s3_region: str = "us-east-1"
    s3_presign_ttl_seconds: int = 300


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()

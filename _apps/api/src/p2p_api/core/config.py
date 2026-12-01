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

    database_url: str = "postgresql+asyncpg://p2p:p2p@localhost:5432/p2p"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_echo: bool = False

    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"
    redis_lock_ttl_ms: int = 10_000

    otel_enabled: bool = True
    otel_service_name: str = "p2p-api"
    otel_exporter_otlp_endpoint: str = "http://localhost:4317"

    order_ttl_seconds: int = 600
    qr_min_remaining_ttl_seconds: int = 90
    awaiting_receipt_buffer_seconds: int = 300
    on_hold_timeout_seconds: int = 3600
    trader_max_cancels_per_hour: int = 3
    trader_consecutive_skips_limit: int = 3

    rate_provider_url: str | None = None
    rate_provider_timeout_seconds: float = 3.0
    rate_cache_ttl_seconds: int = 30
    default_exchange_rate: Decimal = Field(default=Decimal("90.000000"))
    default_platform_spread: Decimal = Field(default=Decimal("2.500000"))

    bybit_ws_enabled: bool = True
    bybit_ws_url: str = "wss://stream.bybit.com/v5/public/spot"
    bybit_ws_symbol: str = "USDTRUB"
    bybit_ws_ping_interval_seconds: float = 20.0
    bybit_ws_cache_ttl_seconds: int = 60

    tron_listener_enabled: bool = False
    tron_api_url: str = "https://api.trongrid.io"
    tron_api_key: str | None = None
    tron_usdt_contract: str = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
    tron_poll_interval_seconds: float = 15.0
    tron_min_confirmations: int = 19

    tron_fee_station_enabled: bool = False
    tron_fee_station_provider: str = "feee_io"
    tron_fee_station_api_url: str = "https://api.feee.io"
    tron_fee_station_api_key: str | None = None
    tron_hot_wallet_address: str | None = None
    tron_hot_wallet_private_key: str | None = None
    tron_energy_min_threshold: int = 32_000
    tron_energy_rental_duration_hours: int = 1

    tron_hd_wallet_mnemonic: str | None = None
    tron_hd_wallet_passphrase: str = ""

    tron_sweeper_enabled: bool = False
    tron_sweeper_min_usdt: Decimal = Field(default=Decimal("10.000000"))
    tron_sweeper_gas_trx: Decimal = Field(default=Decimal("15.000000"))
    tron_sweeper_min_trx_for_fee: Decimal = Field(default=Decimal("5.000000"))
    tron_sweeper_interval_seconds: float = 300.0

    tron_signer_enabled: bool = False
    tron_signer_daily_limit_usdt: Decimal = Field(default=Decimal("10000.000000"))
    tron_signer_max_single_usdt: Decimal = Field(default=Decimal("2000.000000"))
    tron_signer_min_trx_balance: Decimal = Field(default=Decimal("20.000000"))
    tron_signer_mock: bool = False

    crypto_pay_enabled: bool = False
    crypto_pay_api_token: str | None = None
    crypto_pay_base_url: str = "https://pay.crypt.bot/api"
    crypto_pay_asset: str = "USDT"
    crypto_pay_invoice_expires_in_seconds: int = 3600
    crypto_pay_mock: bool = False

    cors_allowed_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://localhost:5173",
            "http://localhost:8000",
        ]
    )
    cors_allow_credentials: bool = True
    cors_allow_methods: list[str] = Field(default_factory=lambda: ["*"])
    cors_allow_headers: list[str] = Field(default_factory=lambda: ["*"])
    security_hsts_seconds: int = 31536000
    security_hsts_include_subdomains: bool = True
    security_hsts_preload: bool = True

    rate_limit_enabled: bool = True
    rate_limit_login_per_minute: int = 10
    rate_limit_2fa_per_minute: int = 5
    rate_limit_order_create_per_minute: int = 20
    rate_limit_general_per_minute: int = 120

    db_statement_timeout_ms: int = 5000
    db_idle_in_transaction_session_timeout_ms: int = 3000
    db_lock_timeout_ms: int = 2000

    min_withdrawal_usdt: Decimal = Field(default=Decimal("50.000000"))
    default_network_fee_usdt: Decimal = Field(default=Decimal("1.500000"))
    starter_min_order_rub: Decimal = Field(default=Decimal("1000.00"))
    starter_max_order_rub: Decimal = Field(default=Decimal("15000.00"))
    trader_min_available_usdt: Decimal = Field(default=Decimal("15.000000"))
    trader_withdrawal_cooldown_hours: int = 24
    whitelist_unlock_delay_hours: int = 24
    insurance_lock_days: int = 5

    jwt_secret_key: str = "jwt_dev_secret_change_me_in_production"
    jwt_access_token_expires_seconds: int = 3600
    jwt_refresh_token_expires_seconds: int = 86400 * 7

    telegram_bot_token: str | None = None
    telegram_api_url: str = "http://localhost:8088/v1/telegram"
    telegram_ops_chat_id: str | None = None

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

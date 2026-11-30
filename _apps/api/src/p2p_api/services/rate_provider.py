"""Exchange rate provider wrapper for backward compatibility."""

from p2p_rates import (
    DEFAULT_BYBIT_SYMBOL,
    DEFAULT_BYBIT_WS_URL,
    RATE_CACHE_KEY,
    BybitRateStreamer,
    BybitStreamerConfig,
    RateConfig,
    RateConfigProtocol,
    RateProvider,
)

__all__ = [
    "DEFAULT_BYBIT_SYMBOL",
    "DEFAULT_BYBIT_WS_URL",
    "RATE_CACHE_KEY",
    "BybitRateStreamer",
    "BybitStreamerConfig",
    "RateConfig",
    "RateConfigProtocol",
    "RateProvider",
]

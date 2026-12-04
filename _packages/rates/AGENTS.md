# `_packages/rates` — Exchange Rates & Bybit Streamer Agent Guide (`p2p_rates`)

Guide for AI agents developing the `USDT/RUB` exchange rate library (`package = "p2p-rates"`,
`Python >= 3.15`). This package handles reference rate lookup, Redis caching, and the background
Bybit V5 WebSocket streamer.

**Context:**

- Root rules: [../../AGENTS.md](../../AGENTS.md);
- Domain core (`quantize_usdt`): [../domain/AGENTS.md](../domain/AGENTS.md);
- Agent development automation: [../../docs/AGENT_AUTOMATION.md](../../docs/AGENT_AUTOMATION.md).

---

## 1. Module Map (`src/p2p_rates/`)

- `__init__.py` — public exports (`RATE_CACHE_KEY`, `DEFAULT_BYBIT_WS_URL`, `DEFAULT_BYBIT_SYMBOL`,
  `RateConfig`, `RateConfigProtocol`, `RateProvider`, `BybitStreamerConfig`, `BybitRateStreamer`);
- `provider.py` — `RateProvider`: multi-tier `USDT/RUB` rate resolution
  (`RATE_CACHE_KEY = "rate:usdt_rub:latest"` in Redis -> external HTTP `rate_provider_url` with
  `tenacity` retries -> `default_exchange_rate`);
- `bybit_ws.py` — `BybitRateStreamer`: async WebSocket client for
  `wss://stream.bybit.com/v5/public/spot` (subscribes to `tickers.USDTRUB`, heartbeat ping,
  exponential backoff reconnect, writes rate to Redis with TTL);
- `tests/test_bybit_ws.py` — streamer and ticker parsing tests.

---

## 2. Critical Rules for `p2p_rates`

1. **Isolation from `_apps/api`:** this package depends only on `p2p-domain`, `httpx`, `redis`,
   `tenacity`, and `websockets`. Imports from `p2p_api` (including `Settings`, ORM models, metrics)
   are **forbidden** — configuration is passed via `RateConfigProtocol` / `RateConfig` /
   `BybitStreamerConfig`.
2. **Precision & quantization:** any rate read from Redis, HTTP, or WebSocket messages must be
   parsed via `Decimal(str(...))` and quantized via `p2p_domain.finance.quantize_usdt(...)`, with a
   `rate > Decimal("0")` check.
3. **Resilience (Graceful Degradation):**
   - A Redis read or write failure in `RateProvider` must not fail the request — log a warning and
     fall back to the next tier;
   - `BybitRateStreamer` must handle `asyncio.CancelledError` cleanly in `stop()` and cap reconnect
     delays at `max_reconnect_delay_seconds`.
4. **Non-blocking I/O:** use only `httpx.AsyncClient`, `redis.asyncio.Redis`, and
   `websockets.asyncio`.

---

## 3. Verification Commands for `_packages/rates`

```sh
uv run --no-sync --all-packages ruff check _packages/rates
uv run --no-sync --all-packages ruff format --check _packages/rates
uv run --no-sync --all-packages ty check
uv run --no-sync --all-packages pytest _packages/rates/tests
```

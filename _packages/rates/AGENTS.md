# `_packages/rates` — Exchange Rates & Bybit Streamer Agent Guide (`p2p_rates`)

Инструкция для AI-агентов по разработке библиотеки котировок `USDT/RUB` (`package = "p2p-rates"`,
`Python >= 3.15`). Пакет отвечает за получение эталонного курса, кэширование в Redis и фоновый
WebSocket-стример Bybit V5.

**Контекст:**

- Корневые правила: [../../AGENTS.md](../../AGENTS.md);
- Доменное ядро (`quantize_usdt`): [../domain/AGENTS.md](../domain/AGENTS.md);
- Автоматизация разработки агентом:
  [../../docs/AGENT_AUTOMATION.md](../../docs/AGENT_AUTOMATION.md).

---

## 1. Карта модулей (`src/p2p_rates/`)

- `__init__.py` — публичный экспорт (`RATE_CACHE_KEY`, `DEFAULT_BYBIT_WS_URL`,
  `DEFAULT_BYBIT_SYMBOL`, `RateConfig`, `RateConfigProtocol`, `RateProvider`, `BybitStreamerConfig`,
  `BybitRateStreamer`);
- `provider.py` — `RateProvider`: многоуровневое получение курса `USDT/RUB`
  (`RATE_CACHE_KEY = "rate:usdt_rub:latest"` в Redis -> внешний HTTP `rate_provider_url` с
  `tenacity`-ретраями -> `default_exchange_rate`);
- `bybit_ws.py` — `BybitRateStreamer`: асинхронный WebSocket-клиент
  `wss://stream.bybit.com/v5/public/spot` (подписка на `tickers.USDTRUB`, heartbeat ping,
  exponential backoff reconnect, запись курса в Redis с TTL);
- `tests/test_bybit_ws.py` — тесты стримера и парсинга тикеров.

---

## 2. Критические правила для `p2p_rates`

1. **Изоляция от `_apps/api`:** пакет зависит только от `p2p-domain`, `httpx`, `redis`, `tenacity`,
   `websockets`. Импорты из `p2p_api` (включая `Settings`, ORM-модели, метрики) **запрещены** —
   конфигурация принимается через `RateConfigProtocol` / `RateConfig` / `BybitStreamerConfig`.
2. **Точность и квантование:** любой курс, прочитанный из Redis, HTTP или WebSocket-сообщения,
   должен преобразовываться через `Decimal(str(...))` и квантоваться через
   `p2p_domain.finance.quantize_usdt(...)`, с проверкой `rate > Decimal("0")`.
3. **Устойчивость к сбоям (Graceful Degradation):**
   - Ошибка чтения или записи Redis в `RateProvider` не должна ронять запрос — логируй warning и
     переходи к следующему fallback-уровню;
   - `BybitRateStreamer` должен корректно обрабатывать `asyncio.CancelledError` в `stop()` и
     ограничивать паузу переподключения `max_reconnect_delay_seconds`.
4. **Неблокирующий I/O:** используй только `httpx.AsyncClient`, `redis.asyncio.Redis` и
   `websockets.asyncio`.

---

## 3. Команды проверки `_packages/rates`

```sh
uv run --no-sync --all-packages ruff check _packages/rates
uv run --no-sync --all-packages ruff format --check _packages/rates
uv run --no-sync --all-packages ty check
uv run --no-sync --all-packages pytest _packages/rates/tests
```

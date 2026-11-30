# `_packages/rates` — Exchange Rate Streaming & Provider Agent Guide

Инструкция для AI-агентов по работе с пакетом котировок `p2p-rates` (`src/p2p_rates/`,
`Python >= 3.15`).

**Контекст и нормативные документы:**

- Корневые правила: [../../AGENTS.md](../../AGENTS.md);
- Финансовые инварианты и запрет `float`: [../../docs/STYLEGUIDE.md](../../docs/STYLEGUIDE.md);
- Формулы расчетов и правила округления:
  [../../docs/DATA_MODEL.md](../../docs/DATA_MODEL.md#5-формулы-расчетов-и-правила-округления);
- Контракты создания ордеров и получения котировок:
  [../../docs/API_CONTRACTS.md](../../docs/API_CONTRACTS.md#3-эндпоинты-пользователя-user).

---

## 1. Назначение и архитектурные принципы

`p2p_rates` отвечает за поставку актуального рыночного курса пары `USDT/RUB`:

1. **Единый WebSocket-стример Bybit V5:**
   - Фоновый процесс подключается к публичному сокету Bybit Spot
     (`wss://stream.bybit.com/v5/public/spot`) и подписывается на `tickers.USDTRUB`.
   - **Запрет клиентских сокетов:** на каждый HTTP/клиентский запрос **не создается** отдельный
     WebSocket. Стример работает как singleton background worker в рамках жизненного цикла
     приложения (`lifespan`).
2. **Кэширование в Redis в $O(1)$:**
   - Полученные котировки (`lastPrice`) парсятся в `Decimal` и сохраняются в Redis под ключом
     `rate:usdt_rub:latest` с TTL (по умолчанию 60 секунд).
   - Все запросы создания ордеров, расчета котировок и превью мгновенно читают курс из Redis.
3. **Многоуровневый Fallback:**
   - Если кэш пуст или устарел, провайдер обращается к резервному REST API с ретраями (`tenacity`),
     либо использует сконфигурированный фиксированный курс при недоступности внешних бирж.
4. **Zero-Tolerance к `float`:**
   - Все курсы создаются строго из строк `Decimal(str(raw_price))` и квантуются через `quantize_rub`
     (`Decimal("0.01")`).

---

## 2. Карта модулей

- `src/p2p_rates/bybit_ws.py`:
  - `BybitStreamerConfig` — frozen dataclass конфигурации (WS URL, символ, Redis ключ, TTL, таймауты
    пинга и реконнекта);
  - `BybitRateStreamer` — отказоустойчивый асинхронный фоновый сервис:
    - `start()` / `stop()` — управление жизненным циклом;
    - `_run_loop()` — цикл с автоматическим переподключением и экспоненциальным backoff;
    - `_heartbeat()` — периодическая отправка `{"op": "ping"}` каждые 20 секунд;
    - парсинг снапшотов и инкрементальных дельт `tickers.USDTRUB`.
- `src/p2p_rates/provider.py`:
  - `RATE_CACHE_KEY = "rate:usdt_rub:latest"`;
  - `RateConfigProtocol`, `RateConfig` — контракты конфигурации параметров провайдера;
  - `RateProvider` — фасад для чтения курса:
    - `get_usdt_rub_rate(use_cache=True)` — атомарное чтение из Redis, fallback на REST / default.
- `src/p2p_rates/__init__.py`:
  - Публичный API пакета: `BybitRateStreamer`, `BybitStreamerConfig`, `RateProvider`, `RateConfig`,
    `RATE_CACHE_KEY`.

---

## 3. Обязательные инварианты

1. **Устойчивость к сбоям сети и песочнице:**
   - Разрыв соединения с Bybit или недоступность сети не должны приводить к падению бэкенда. Все
     исключения логируются со структурным контекстом, стример перезапускается в фоне.
   - В тестах запрещено открывать реальные TCP-сокеты (сетевая изоляция песочницы/macOS блокирует
     биндинг портов) — используй мокирование `websockets.connect` через in-memory асинхронные
     генераторы (см. `tests/test_bybit_ws.py`).
2. **Точность округления:**
   - Курс `USDT/RUB` хранится и возвращается с точностью до 2 знаков после запятой (`0.01`), метод
     округления — `ROUND_HALF_UP`.

---

## 4. Команды проверки `_packages/rates`

```sh
# Проверка стилей и линтинг
uv run --no-sync --all-packages ruff check _packages/rates

# Проверка типов
uv run --no-sync --all-packages ty check

# Запуск тестов пакета
uv run --no-sync pytest _packages/rates/tests
```

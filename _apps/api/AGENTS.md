# `_apps/api` — Backend Service Agent Guide

Инструкция для AI-агентов по разработке, миграциям, фоновым задачам и тестированию основного
backend-сервиса (`package = "api"`, `Python >= 3.15`).

**Контекст и смежные инструкции:**

- Корневые правила: [../../AGENTS.md](../../AGENTS.md);
- Автоматизация разработки агентом:
  [../../docs/AGENT_AUTOMATION.md](../../docs/AGENT_AUTOMATION.md);
- Доменные пакеты: [_packages/domain](../../_packages/domain/AGENTS.md),
  [_packages/rates](../../_packages/rates/AGENTS.md),
  [_packages/storage](../../_packages/storage/AGENTS.md),
  [_packages/observability](../../_packages/observability/AGENTS.md).

---

## 1. Структура и границы слоёв (`src/p2p_api/`)

- `main.py` — фабрика `create_app()`, `lifespan` (OTel, `BybitRateStreamer`, startup admin, закрытие
  пулов Redis и DB), middleware (`request_context_middleware`, RED-метрики, `CORS`), обработчики
  `ApiError`, `RequestValidationError` (`400 INVALID_PAYLOAD`), `StarletteHTTPException` и
  `Exception` -> единый `ErrorEnvelope` (`X-Trace-Id`);
- `core/` — `config.py` (`Settings`, `env_prefix="P2P_"`, `get_settings()`), `metrics.py`
  (Prometheus-счётчики и гистограммы), `rate_limit.py` (Redis rate-limiting);
- `api/` — **только HTTP-транспорт** (`health.py`, `metrics.py`, `deps.py`, `openapi.py`,
  `schemas/{__init__,admin,auth,common,orders,trader,user,wallet}.py`,
  `v1/{auth,user,orders,trader,wallet,admin,webhooks,_mappers}.py`). Бизнес-логика, SQL-запросы и
  расчёты балансов в роутерах **запрещены**;
- `services/` — **транзакционные бизнес-сервисы**:
  - Ордера и матчинг: `user_orders.py`, `orders.py`, `order_matching.py`, `receipts.py`,
    `disputes.py`;
  - Двойная запись и финансы: `ledger.py`, `finance_ops.py`, `admin.py`, `trader.py`,
    `trader_profile.py`, `audit.py`;
  - TRC-20 и внешние провайдеры: `hd_wallet.py`, `deposit_listener.py`, `sweeper.py`,
    `tron_signer.py`, `tron_energy.py`, `crypto_pay.py`, `rate_provider.py`, `storage.py`,
    `cache.py`, `notifications.py`, `alerting.py`;
  - Чистая математика, FSM и парсинг делегируются в `p2p_domain`, операции S3 — в `p2p_storage`,
    котировки и Bybit WebSocket — в `p2p_rates`;
- `db/` — `base.py` (`NAMING_CONVENTION`, `USDT_NUMERIC`, `RUB_NUMERIC`, `RATE_NUMERIC`,
  `JSONB_VARIANT`, `TimestampMixin`, `utcnow`), `models.py`, `session.py`, `redis.py`
  (`MAINTENANCE_MODE_KEY`, `CIRCUIT_BREAKER_KEY`, `is_maintenance_mode`,
  `is_circuit_breaker_active`, `redis_distributed_lock`);
- `tasks/` — `celery_app.py` (`celery_app`, `run_async()`, `beat_schedule`), `timers.py`,
  `maintenance.py`, `blockchain.py`, `notifications.py`, `webhooks.py`;
- `codegen.py` и `generated/` (`openapi.json`, `client.py`) — экспорт OpenAPI 3.1 и Python
  `httpx`-клиента `P2PApiClient`;
- `alembic/` — асинхронные миграции (`env.py`, `versions/0001..0006`);
- `tests/` — тесты `api/`, `services/`, `tasks/`, `test_codegen.py`, `test_factories_and_time.py`,
  `conftest.py`.

---

## 2. Критические правила разработки в `_apps/api`

### 2.1. API-схемы и сериализация

- В `api/schemas/` используй `StrictDecimal` / `StrictAmountRub` (отклоняют `bool`, `float`, `int` —
  принимают только `str` / `Decimal`), а в response-схемах форматируй `USDT`/ставки как
  `f"{val:.6f}"` и `RUB` как `f"{val:.2f}"`.
- В `main.py` и новых роутах используй стандартный `JSONResponse` / Pydantic v2 сериализацию с
  `response_model` (`ORJSONResponse` в FastAPI `>= 0.165` устарел и вызывает предупреждения).

### 2.2. Транзакции, леджер и защита от Deadlock

1. **Никогда** не меняй `Account.balance_usdt` напрямую — только через
   `services/ledger.py:post_transaction(...)`, который проверяет `SUM(DEBIT) == SUM(CREDIT)`, строго
   положительные суммы строк (`amount_usdt > 0`), уникальность `idempotency_key` каждой строки
   (`f"{idempotency_key}:{idx}"`) и неотрицательность не-`external` счетов.
2. **Канонический порядок блокировок:**
   - Внешний распределённый лок: `redis_distributed_lock(redis_client, f"order:lock:{order_id}")`
     (освобождение только по Lua CAS-скрипту с токеном);
   - В БД: сначала строка `Order` (`SELECT ... FOR UPDATE`), затем `Trader` / `User` (`FOR UPDATE`),
     затем строки `Account` **строго в порядке `Account.id ASC`** (`ledger.py` сортирует
     `account_ids` и делает `.order_by(Account.id).with_for_update()`).
3. В пакетных задачах `tasks/timers.py`, `tasks/maintenance.py` и `tasks/blockchain.py` используй
   `.with_for_update(skip_locked=True)` и `utcnow()` / `_as_utc()` (SQLite в тестах возвращает naive
   `datetime`).

### 2.3. Асинхронность, внешние вызовы и аудит

- Синхронные SDK (`boto3` в `p2p_storage`, `tronpy` при необходимости) выполняй вне event loop через
  `asyncio.to_thread(...)`.
- Для внешних HTTP-запросов используй `httpx.AsyncClient` с явным таймаутом и `tenacity`-ретраями.
- Фоновые уведомления (Telegram, Celery `.delay()`) отправляй **после** `await session.commit()`,
  чтобы сбой брокера не откатывал подтверждённую финансовую операцию.
- Все финансовые и админские действия логируй через `services/audit.py:record_audit_log(...)`
  (санитизирует `payload` через `p2p_observability.logging.sanitize_payload`).

### 2.4. Alembic и OpenAPI Codegen

- При любом изменении `db/models.py` создавай миграцию в `alembic/versions/` с соблюдением
  `NAMING_CONVENTION` из `db/base.py` и сохранением append-only триггеров
  `prevent_append_only_mutation()` на `ledger_entries` и `audit_logs`.
- При изменении роутов FastAPI или `api/schemas/` обязательно запускай `make codegen` (обновляет
  `_apps/api/generated/openapi.json`, `_apps/api/generated/client.py` и `_apps/web/generated/`).

---

## 3. Тестовая среда (`tests/conftest.py`)

- Тесты запускаются на in-memory SQLite через `_AsyncSessionAdapter` и `fakeredis` с замоканным
  `eval` для Lua-лока, замоканными S3 и Telegram.
- SQLite не исполняет PostgreSQL-триггеры и реальные блокировки `FOR UPDATE` — проверяй инварианты
  вручную, пиши тесты с `time_machine` / `freezegun` и проверяй нулевой баланс леджера.

---

## 4. Команды проверки `_apps/api`

```sh
# Линтинг, форматирование, типы и тесты API (из корня репозитория)
uv run --no-sync --all-packages ruff check _apps/api
uv run --no-sync --all-packages ruff format --check _apps/api
uv run --no-sync --all-packages ty check
uv run --no-sync --all-packages pytest _apps/api/tests

# OpenAPI codegen и проверка дрейфа
make codegen
uv run --no-sync python -m p2p_api.codegen --check

# Проверка консистентности миграций Alembic (единый head, без ветвлений)
cd _apps/api && uv run --no-sync alembic heads && uv run --no-sync alembic branches
```

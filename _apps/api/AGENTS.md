# `_apps/api` — Backend Service Agent Guide

Инструкция для AI-агентов по разработке, миграциям, фоновым задачам и тестированию основного
backend-сервиса (`package = "api"`, `Python >= 3.15`).

**Контекст и нормативные документы:**

- Корневые правила: [../../AGENTS.md](../../AGENTS.md);
- Финансовые инварианты и стиль: [../../docs/STYLEGUIDE.md](../../docs/STYLEGUIDE.md);
- Конечный автомат: [../../docs/STATE_MACHINE.md](../../docs/STATE_MACHINE.md);
- Схема БД, леджер и формулы: [../../docs/DATA_MODEL.md](../../docs/DATA_MODEL.md);
- Контракты API: [../../docs/API_CONTRACTS.md](../../docs/API_CONTRACTS.md).

---

## 1. Структура и границы слоев

- `main.py` — совместимая корневая точка входа (`p2p_api.main:app`);
- `src/p2p_api/main.py` — фабрика `create_app()`, `lifespan` (OTel + закрытие пулов Redis и DB),
  middleware `request_context_middleware` (`X-Trace-Id`, `bind_log_context`, `clear_log_context`),
  обработчики `ApiError` и `RequestValidationError` (`400 INVALID_PAYLOAD`);
- `src/p2p_api/core/config.py` — `Settings` (`pydantic-settings`, `env_prefix="P2P_"`) и
  `get_settings()`;
- `src/p2p_api/api/` — **только HTTP-транспорт** (`health.py`, `deps.py`, `schemas.py`, `v1/` и
  `v1/_mappers.py`). Бизнес-логика, SQL-запросы и расчеты балансов в роутерах **запрещены**;
- `src/p2p_api/services/` — **транзакционные бизнес-сервисы** (`orders.py`, `ledger.py`,
  `finance_ops.py`, `trader.py`, `admin.py`, `audit.py`, `rate_provider.py`, `storage.py`,
  `notifications.py`). Чистая математика, FSM и валидаторы делегируются в `p2p_domain`, операции с
  S3 — в `p2p_storage`, получение котировок и Bybit WebSocket стример — в `p2p_rates`;
- `src/p2p_api/db/` — `base.py` (`NAMING_CONVENTION`, `USDT_NUMERIC`, `RUB_NUMERIC`, `RATE_NUMERIC`,
  `JSONB_VARIANT`, `TimestampMixin`, `utcnow`), `models.py`, `session.py`, `redis.py`
  (`MAINTENANCE_MODE_KEY`, `is_maintenance_mode`, `redis_distributed_lock`);
- `src/p2p_api/tasks/` — `celery_app.py` (`celery_app`, `run_async()`, `beat_schedule`),
  `timers.py`, `maintenance.py`, `notifications.py`, legacy `webhooks.py`;
- `src/p2p_api/codegen.py` и `generated/` (`openapi.json`, `client.py`) — генерация OpenAPI 3.1 и
  Python `httpx`-клиента;
- `alembic/` — асинхронный Alembic (`env.py`, `versions/0001..0003`);
- `tests/` — тесты `api/`, `services/`, `tasks/`, `test_codegen.py`, `test_factories_and_time.py`,
  `conftest.py`.

---

## 2. Критические правила разработки в `_apps/api`

### 2.1. API-схемы и сериализация

- В `api/schemas.py` используй `StrictDecimal` / `StrictAmountRub` (отклоняют `bool`, `float`, `int`
  — принимают только `str` / `Decimal`), а в response-схемах форматируй `USDT`/ставки как
  `f"{val:.6f}"` и `RUB` как `f"{val:.2f}"`.
- **Важно про FastAPI `>= 0.165`:** `ORJSONResponse` признан устаревшим в FastAPI `>= 0.165`
  (вызывает deprecation-диагностику в `ty check`). В новом коде и при рефакторинге `main.py`
  используй стандартную Pydantic v2 JSON-сериализацию с возвращаемым типом / `response_model`.

### 2.2. Транзакции, леджер и защита от Deadlock

1. **Никогда** не меняй `Account.balance_usdt` напрямую — только через
   `services/ledger.py:post_transaction(...)`, который проверяет `SUM(DEBIT) == SUM(CREDIT)`, строго
   положительные суммы строк (`amount_usdt > 0`), уникальность `idempotency_key` каждой строки
   (`f"{idempotency_key}:{idx}"`) и неотрицательность не-`external` счетов.
2. **Канонический порядок блокировок:**
   - Внешний распределенный лок: `redis_distributed_lock(redis_client, f"order:lock:{order_id}")`
     (освобождение только по Lua CAS-скрипту с токеном);
   - В БД: сначала строка `Order` (`SELECT ... FOR UPDATE`), затем `Trader` / `User` (`FOR UPDATE`),
     затем строки `Account` **строго в порядке `Account.id ASC`** (`ledger.py` уже сортирует
     `account_ids` и делает `.order_by(Account.id).with_for_update()`).
3. В задачах `tasks/timers.py` и `tasks/maintenance.py` для пакетной обработки используй
   `.with_for_update(skip_locked=True)` и `utcnow()` / `_as_utc()` (SQLite в тестах возвращает naive
   `datetime`).

### 2.3. Асинхронность, внешние вызовы и аудит

- Синхронные SDK (`boto3` в `services/storage.py`) всегда оборачивай в `asyncio.to_thread(...)`.
- Для внешних HTTP-запросов (`RateProvider`, Telegram) используй `httpx.AsyncClient` с явным
  таймаутом (`Settings.rate_provider_timeout_seconds`) и `tenacity`-ретраями при сетевых сбоях.
- Фоновые уведомления (Telegram, Celery `.delay()`) отправляй **после** `await session.commit()`,
  чтобы сбой брокера не откатывал подтвержденную финансовую операцию.
- Все финансовые и админские действия логируй через `services/audit.py:record_audit_log(...)` (он
  санитизирует `payload` через `p2p_observability.logging.sanitize_payload`).

### 2.4. Alembic и OpenAPI Codegen

- При любом изменении `db/models.py` создавай миграцию в `alembic/versions/` с соблюдением
  `NAMING_CONVENTION` из `db/base.py` и сохранением append-only триггеров
  `prevent_append_only_mutation()` на `ledger_entries` и `audit_logs`.
- При изменении роутов FastAPI или `api/schemas.py` обязательно обновляй
  `_apps/api/generated/openapi.json` и `_apps/api/generated/client.py` через `make codegen`.

---

## 3. Текущий статус кода vs целевой MVP (`docs/`)

При работе с `_apps/api` учитывай фактическое состояние кода:

- **Полноценная JWT-аутентификация (`api/v1/auth.py`):** подключена в `main.py` под префиксом
  `/v1/auth`, поддерживает регистрацию пользователей/трейдеров, валидацию Telegram WebApp
  `initData`, Argon2-хэширование, выпуск и обновление JWT-токенов (`HS256`) и двухфакторную проверку
  TOTP (`RFC 6238`).
- **Каноническая модель User / Trader / Admin:** API-маршруты полностью соответствуют контрактам
  [docs/API_CONTRACTS.md](../../docs/API_CONTRACTS.md): `/v1/user/` (ордера, квоты, просмотр),
  `/v1/trader/` (взятие, подтверждение, чеки, споры по просрочке), `/v1/admin/` (споры,
  переназначения, аудит, мейнтенанс) и `/v1/wallet/` (TRC-20 депозиты и выводы).
- **Пакетная модульность:** работа с хранилищем объектов вынесена в `_packages/storage`
  (`p2p_storage`), стриминг котировок Bybit и кэширование в Redis — в `_packages/rates`
  (`p2p_rates`).
- **Тестовая среда (`tests/conftest.py`):** тесты запускаются на in-memory SQLite через
  `_AsyncSessionAdapter` и `fakeredis` с замоканным `eval` для Lua-лока, замоканными S3 и Telegram.
  Учитывай, что SQLite не исполняет PostgreSQL-триггеры и реальную конкурентную блокировку
  `FOR UPDATE` — проверяй их логику внимательно и пиши тесты с `time_machine` / `freezegun` и
  `assert_ledger_zero_sum`.

---

## 4. Команды проверки `_apps/api`

```sh
# Линтинг, типы и тесты API (из корня репозитория)
uv run --no-sync --all-packages ruff check _apps/api
uv run --no-sync --all-packages ty check
uv run --no-sync pytest _apps/api/tests

# OpenAPI codegen и проверка дрейфа
make codegen
uv run --no-sync python -m p2p_api.codegen --check

# Проверка консистентности миграций Alembic (единый head, без ветвлений)
cd _apps/api && uv run --no-sync alembic heads && uv run --no-sync alembic branches
```

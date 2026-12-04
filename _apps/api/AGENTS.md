# `_apps/api` — Backend Service Agent Guide

Guide for AI agents on developing, migrating, running background tasks, and testing the main backend
service (`package = "api"`, `Python >= 3.15`).

**Context & related guides:**

- Root rules: [../../AGENTS.md](../../AGENTS.md);
- Agent development automation: [../../docs/AGENT_AUTOMATION.md](../../docs/AGENT_AUTOMATION.md);
- Domain packages: [_packages/domain](../../_packages/domain/AGENTS.md),
  [_packages/rates](../../_packages/rates/AGENTS.md),
  [_packages/storage](../../_packages/storage/AGENTS.md),
  [_packages/observability](../../_packages/observability/AGENTS.md).

---

## 1. Structure & Layer Boundaries (`src/p2p_api/`)

- `main.py` — `create_app()` factory, `lifespan` (OTel, `BybitRateStreamer`, startup admin, closing
  Redis and DB pools), middleware (`request_context_middleware`, RED metrics, `CORS`), exception
  handlers for `ApiError`, `RequestValidationError` (`400 INVALID_PAYLOAD`),
  `StarletteHTTPException`, and `Exception` -> unified `ErrorEnvelope` (`X-Trace-Id`);
- `core/` — `config.py` (`Settings`, `env_prefix="P2P_"`, `get_settings()`), `metrics.py`
  (Prometheus counters and histograms), `rate_limit.py` (Redis rate-limiting);
- `api/` — **HTTP transport only** (`health.py`, `metrics.py`, `deps.py`, `openapi.py`,
  `schemas/{__init__,admin,auth,common,orders,trader,user,wallet}.py`,
  `v1/{auth,user,orders,trader,wallet,admin,webhooks,_mappers}.py`). Business logic, SQL queries,
  and balance calculations are **forbidden** in routers;
- `services/` — **transactional business services**:
  - Orders and matching: `user_orders.py`, `orders.py`, `order_matching.py`, `receipts.py`,
    `disputes.py`;
  - Double-entry ledger and finance: `ledger.py`, `finance_ops.py`, `admin.py`, `trader.py`,
    `trader_profile.py`, `audit.py`;
  - TRC-20 and external providers: `hd_wallet.py`, `deposit_listener.py`, `sweeper.py`,
    `tron_signer.py`, `tron_energy.py`, `crypto_pay.py`, `rate_provider.py`, `storage.py`,
    `cache.py`, `notifications.py`, `alerting.py`;
  - Pure math, FSM, and parsing are delegated to `p2p_domain`, S3 operations to `p2p_storage`, and
    quotes / Bybit WebSocket to `p2p_rates`;
- `db/` — `base.py` (`NAMING_CONVENTION`, `USDT_NUMERIC`, `RUB_NUMERIC`, `RATE_NUMERIC`,
  `JSONB_VARIANT`, `TimestampMixin`, `utcnow`), `models.py`, `session.py`, `redis.py`
  (`MAINTENANCE_MODE_KEY`, `CIRCUIT_BREAKER_KEY`, `is_maintenance_mode`,
  `is_circuit_breaker_active`, `redis_distributed_lock`);
- `tasks/` — `celery_app.py` (`celery_app`, `run_async()`, `beat_schedule`), `timers.py`,
  `maintenance.py`, `blockchain.py`, `notifications.py`, `webhooks.py`;
- `codegen.py` and `generated/` (`openapi.json`, `client.py`) — OpenAPI 3.1 export and Python
  `httpx` client `P2PApiClient`;
- `alembic/` — async migrations (`env.py`, `versions/0001..0006`);
- `tests/` — tests under `api/`, `services/`, `tasks/`, `test_codegen.py`,
  `test_factories_and_time.py`, `conftest.py`.

---

## 2. Critical Development Rules in `_apps/api`

### 2.1. API Schemas & Serialization

- In `api/schemas/`, use `StrictDecimal` / `StrictAmountRub` (they reject `bool`, `float`, and
  `int`, accepting only `str` / `Decimal`), and format `USDT`/rates as `f"{val:.6f}"` and `RUB` as
  `f"{val:.2f}"` in response schemas.
- In `main.py` and new routes, use standard `JSONResponse` / Pydantic v2 serialization with
  `response_model` (`ORJSONResponse` is deprecated in FastAPI `>= 0.165` and emits warnings).

### 2.2. Transactions, Ledger & Deadlock Prevention

1. **Never** mutate `Account.balance_usdt` directly — only via
   `services/ledger.py:post_transaction(...)`, which enforces `SUM(DEBIT) == SUM(CREDIT)`, strictly
   positive line amounts (`amount_usdt > 0`), unique `idempotency_key` per line
   (`f"{idempotency_key}:{idx}"`), and non-negative balances on non-`external` accounts.
2. **Canonical lock order:**
   - External distributed lock: `redis_distributed_lock(redis_client, f"order:lock:{order_id}")`
     (released only via Lua CAS script with token);
   - In DB: `Order` row first (`SELECT ... FOR UPDATE`), then `Trader` / `User` (`FOR UPDATE`), then
     `Account` rows **strictly ordered by `Account.id ASC`** (`ledger.py` sorts `account_ids` and
     runs `.order_by(Account.id).with_for_update()`).
3. In batch jobs (`tasks/timers.py`, `tasks/maintenance.py`, `tasks/blockchain.py`), use
   `.with_for_update(skip_locked=True)` and `utcnow()` / `_as_utc()` (SQLite in tests returns naive
   `datetime`).

### 2.3. Async, External Calls & Auditing

- Run synchronous SDKs (`boto3` in `p2p_storage`, `tronpy` where needed) off the event loop via
  `asyncio.to_thread(...)`.
- For outbound HTTP requests, use `httpx.AsyncClient` with explicit timeouts and `tenacity` retries.
- Dispatch background notifications (Telegram, Celery `.delay()`) **after** `await session.commit()`
  so a broker failure never rolls back a committed financial operation.
- Log all financial and admin actions via `services/audit.py:record_audit_log(...)` (sanitizes
  `payload` via `p2p_observability.logging.sanitize_payload`).

### 2.4. Alembic & OpenAPI Codegen

- On any change to `db/models.py`, create a migration in `alembic/versions/` following
  `NAMING_CONVENTION` from `db/base.py` and preserving `prevent_append_only_mutation()` triggers on
  `ledger_entries` and `audit_logs`.
- On any change to FastAPI routes or `api/schemas/`, always run `make codegen` (updates
  `_apps/api/generated/openapi.json`, `_apps/api/generated/client.py`, and `_apps/web/generated/`).

---

## 3. Test Environment (`tests/conftest.py`)

- Tests run against in-memory SQLite via `_AsyncSessionAdapter` and `fakeredis` with mocked `eval`
  for the Lua lock, plus mocked S3 and Telegram.
- SQLite does not execute PostgreSQL triggers or real `FOR UPDATE` locks — verify invariants
  manually, write time-dependent tests with `time_machine` / `freezegun`, and assert zero-sum ledger
  balances.

---

## 4. Verification Commands for `_apps/api`

```sh
# Linting, formatting, typecheck, and API tests (from repo root)
uv run --no-sync --all-packages ruff check _apps/api
uv run --no-sync --all-packages ruff format --check _apps/api
uv run --no-sync --all-packages ty check
uv run --no-sync --all-packages pytest _apps/api/tests

# OpenAPI codegen and drift check
make codegen
uv run --no-sync python -m p2p_api.codegen --check

# Alembic migration consistency (single head, no branches)
cd _apps/api && uv run --no-sync alembic heads && uv run --no-sync alembic branches
```

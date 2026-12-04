# `_packages/observability` — Logging & OpenTelemetry Agent Guide (`p2p_observability`)

Guide for AI agents working with structured JSON logging, secret redaction, and OpenTelemetry
(`package = "p2p-observability"`, `Python >= 3.15`).

**Context:**

- Root rules: [../../AGENTS.md](../../AGENTS.md);
- Agent development automation: [../../docs/AGENT_AUTOMATION.md](../../docs/AGENT_AUTOMATION.md).

---

## 1. Module Map (`src/p2p_observability/`)

- `logging.py` — `ContextVar` variables (`trace_id_var`, `order_id_var`, `merchant_id_var`,
  `trader_id_var`, `user_id_var`, `role_var`, `client_ip_var`, `user_agent_var`),
  `bind_log_context()`, `clear_log_context()`, `get_current_trace_id()`, `sanitize_payload()`,
  `SENSITIVE_KEYS`, `JsonFormatter`, `configure_logging()`;
- `telemetry.py` — global setup of OTLP gRPC exporters (`TracerProvider`, `MeterProvider`,
  `LoggerProvider`) via `configure_telemetry(...)` and instrumentation helpers:
  - `instrument_fastapi_and_db(app, engine)` (`FastAPI` + `SQLAlchemy` async engine);
  - `instrument_celery()` (`Celery`);
  - built-in `HTTPXClientInstrumentor` and `RedisInstrumentor` instrumentation;
- `tests/test_logging_and_redaction.py` — tests for JSON formatting, context binding, and secret
  redaction.

---

## 2. Critical Rules for `p2p_observability`

1. **Zero-Tolerance for secret leaks:**
   - All logs, audit events, and diagnostic payloads pass through `sanitize_payload(...)`;
   - Keys in `SENSITIVE_KEYS` and substrings matching `secret`, `password`, `private_key`, `card`,
     or `token` are automatically replaced with `"[REDACTED]"`. Whenever new sensitive fields are
     introduced (e.g., seed phrases, TOTP codes, webhook tokens), expand `SENSITIVE_KEYS` / marker
     patterns and add a test in `tests/test_logging_and_redaction.py`.
2. **`ContextVar` cleanup:** callers (HTTP middleware in `p2p_api/main.py` and Celery tasks) must
   call `clear_log_context()` inside a `finally` block so request/task context never leaks across
   coroutines.
3. **Telemetry degradation:** OTel initialization must never crash the application when the OTLP
   collector is unreachable (`otel_enabled=False` in tests and local debugging without a collector).
4. **Isolation from `_apps/api`:** imports from `p2p_api` and `p2p_domain` are unnecessary and
   forbidden.

---

## 3. Verification Commands for `_packages/observability`

```sh
uv run --no-sync --all-packages ruff check _packages/observability
uv run --no-sync --all-packages ruff format --check _packages/observability
uv run --no-sync --all-packages ty check
uv run --no-sync --all-packages pytest _packages/observability/tests
```

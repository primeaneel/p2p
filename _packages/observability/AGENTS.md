# `_packages/observability` — Logging & OpenTelemetry Agent Guide (`p2p_observability`)

Инструкция для AI-агентов по работе со структурным JSON-логированием, маскированием секретов и
OpenTelemetry (`package = "p2p-observability"`, `Python >= 3.15`).

**Контекст:**

- Корневые правила: [../../AGENTS.md](../../AGENTS.md);
- Автоматизация разработки агентом:
  [../../docs/AGENT_AUTOMATION.md](../../docs/AGENT_AUTOMATION.md).

---

## 1. Карта модулей (`src/p2p_observability/`)

- `logging.py` — `ContextVar`-переменные (`trace_id_var`, `order_id_var`, `merchant_id_var`,
  `trader_id_var`, `user_id_var`, `role_var`, `client_ip_var`, `user_agent_var`),
  `bind_log_context()`, `clear_log_context()`, `get_current_trace_id()`, `sanitize_payload()`,
  `SENSITIVE_KEYS`, `JsonFormatter`, `configure_logging()`;
- `telemetry.py` — глобальная настройка OTLP gRPC экспортеров (`TracerProvider`, `MeterProvider`,
  `LoggerProvider`) через `configure_telemetry(...)` и инструментирование:
  - `instrument_fastapi_and_db(app, engine)` (`FastAPI` + `SQLAlchemy` async engine);
  - `instrument_celery()` (`Celery`);
  - встроенное инструментирование `HTTPXClientInstrumentor` и `RedisInstrumentor`;
- `tests/test_logging_and_redaction.py` — тесты JSON-формата, контекста и редакции секретов.

---

## 2. Критические правила для `p2p_observability`

1. **Zero-Tolerance на утечку секретов:**
   - Все логи, audit-события и диагностические payload проходят через `sanitize_payload(...)`;
   - Ключи из `SENSITIVE_KEYS` и подстроки `secret`, `password`, `private_key`, `card`, `token`
     автоматически заменяются на `"[REDACTED]"`. При появлении новых чувствительных полей (например,
     seed-фразы, TOTP-коды, webhook-токены) обязательно расширяй `SENSITIVE_KEYS` / список маркеров
     и добавляй тест в `tests/test_logging_and_redaction.py`.
2. **Очистка `ContextVar`:** вызывающий код (HTTP middleware в `p2p_api/main.py` и Celery-задачи)
   обязан вызывать `clear_log_context()` в блоке `finally`, чтобы контекст запроса/задачи не
   протекал между корутинами.
3. **Деградация телеметрии:** инициализация OTel не должна приводить к падению приложения при
   недоступном OTLP-коллекторе (`otel_enabled=False` в тестах и локальной отладке без коллектора).
4. **Изоляция от `_apps/api`:** импорты из `p2p_api` и `p2p_domain` не требуются и запрещены.

---

## 3. Команды проверки `_packages/observability`

```sh
uv run --no-sync --all-packages ruff check _packages/observability
uv run --no-sync --all-packages ruff format --check _packages/observability
uv run --no-sync --all-packages ty check
uv run --no-sync --all-packages pytest _packages/observability/tests
```

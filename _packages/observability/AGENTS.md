# `_packages/observability` — Logging & OpenTelemetry Agent Guide

Инструкция для AI-агентов по работе с пакетом структурированного логирования и телеметрии
`p2p-observability` (`src/p2p_observability/`, `Python >= 3.15`).

**Контекст и нормативные документы:**

- Корневые правила: [../../AGENTS.md](../../AGENTS.md);
- Требования безопасности и логирования:
  [../../docs/STYLEGUIDE.md](../../docs/STYLEGUIDE.md#33-безопасность-аудит-и-логирование);
- Сбор и маршрутизация телеметрии:
  [../../infrastructure/otel/otel-collector-config.yaml](../../infrastructure/otel/otel-collector-config.yaml),
  [../../infrastructure/logstash/pipeline/logstash.conf](../../infrastructure/logstash/pipeline/logstash.conf),
  [../../infrastructure/prometheus/rules/alerts.yml](../../infrastructure/prometheus/rules/alerts.yml).

---

## 1. Назначение и границы пакета

`p2p_observability` отвечает за:

1. Однострочное JSON-логирование в `stdout` с привязкой к OpenTelemetry `trace_id`/`span_id` и
   бизнес-контексту (`order_id`, `user_id`/`merchant_id`, `trader_id`);
2. Рекурсивное редактирование секретов (`sanitize_payload`) перед выводом в логи и сохранением в
   `audit_logs`;
3. Инициализацию OpenTelemetry (traces, metrics, logs через OTLP gRPC) и авто-инструментацию
   `FastAPI`, `SQLAlchemy`, `Redis`, `HTTPX`, `Celery`.

**Границы:** пакет зависит только от `opentelemetry-*` (см. `pyproject.toml`) и не должен
импортировать `_apps/api` или `_packages/domain`.

---

## 2. Карта модулей

- `src/p2p_observability/logging.py`:
  - `ContextVar` контекст: `trace_id_var`, `order_id_var`, `merchant_id_var` (legacy),
    `trader_id_var`;
  - `bind_log_context(...)`, `clear_log_context()`, `get_current_trace_id()`;
  - `SENSITIVE_KEYS` и `sanitize_payload(data)` — заменяет чувствительные значения (включая
    вложенные `dict` и `list`) на `"[REDACTED]"`;
  - `JsonLogFormatter(service_name)` — формирует JSON с `@timestamp`, `level`, `logger`, `service`,
    `message`, `trace_id`, `span_id`, идентификаторами сущностей, санитизированным `extra_fields`
    под ключом `context` и `exception`;
  - `configure_logging(level, service_name)` — настраивает root logger на вывод в `sys.stdout`.
- `src/p2p_observability/telemetry.py`:
  - `configure_telemetry(service_name, environment, otlp_endpoint, log_level, otel_enabled)` —
    идемпотентная настройка `TracerProvider`, `MeterProvider` (интервал экспорта `15_000` мс),
    `LoggerProvider`, `LoggingHandler`, а также `HTTPXClientInstrumentor` и `RedisInstrumentor`
    (защита от повторной инициализации через `_otel_initialized`);
  - `instrument_fastapi_and_db(app, engine)` — передавать `engine.sync_engine` для async
    `SQLAlchemy`;
  - `instrument_celery()` — подключается в сигнале `worker_process_init` Celery-воркера.

---

## 3. Обязательные правила и совместимость

1. **Безопасность и санитайзинг:**
   - Никакие пароли, JWT (`access_token`/`refresh_token`), заголовок `Authorization`, коды 2FA
     (`X-2FA-Code`, `totp_code`), TOTP-секреты, приватные ключи кошельков и реквизиты карт не должны
     попадать в логи в открытом виде;
   - `sanitize_payload` используется не только при форматировании логов, но и напрямую в
     `_apps/api/src/p2p_api/services/audit.py` для `audit_logs.payload_sanitized` — не ломай
     контракт функции.
2. **Очистка ContextVar:**
   - При каждом вызове `bind_log_context(...)` в HTTP middleware или фоновых задачах вызывающая
     сторона обязана вызывать `clear_log_context()` в `finally`, иначе идентификаторы протекут в
     следующие корутины/задачи.
3. **Совместимость с инфраструктурой мониторинга:**
   - Имена полей JSON-логов и метрик связаны с `otel-collector-config.yaml`, `logstash.conf`
     (`resourceLogs`, индекс `p2p-logs-*`), `p2p-traces`, `p2p-metrics` и алертами Prometheus
     (`p2p_http_server_duration_count`, `p2p_http_server_duration_bucket`). При переименовании полей
     проверяй дашборд Grafana (`infrastructure/grafana/dashboards/p2p-overview.json`) и конфиги
     коллектора.

---

## 4. Статус соответствия целевому MVP (`docs/`)

- В `logging.py` сейчас используется `merchant_id_var` и поле `"merchant_id"` в JSON-пейлоаде. По
  целевой документации ([docs/STYLEGUIDE.md](../../docs/STYLEGUIDE.md),
  [docs/DATA_MODEL.md](../../docs/DATA_MODEL.md)) вместо мерчанта должен пробрасываться `user_id`
  (`user_id_var`). При миграции обнови также `audit.py`, `main.py` и тесты.
- В `SENSITIVE_KEYS` / маркеры `sanitize_payload` при миграции к JWT и 2FA стоит явно добавить
  `x-2fa-code`, `totp_code`, `jwt` (маркер `"token"` уже покрывает `access_token` / `refresh_token`,
  но не `x-2fa-code` / `totp_code` / `jwt`).

---

## 5. Команды проверки `_packages/observability`

```sh
uv run --no-sync --all-packages ruff check _packages/observability
uv run --no-sync --all-packages ty check
uv run --no-sync pytest _packages/observability

# После изменений проверь интеграцию с _apps/api:
uv run --no-sync --all-packages pytest
```

# ADR-0002: Стек Backend API, фоновых задач и Observability

- **Статус:** Accepted
- **Дата:** 2026-11-28

## Контекст

В [ADR-0001](./0001-tech-stack-and-ledger.md) зафиксированы базовый язык монорепозитория
(`Python >= 3.15`, `FastAPI`), `PostgreSQL`, `Redis` и финансовые инварианты. Перед началом
реализации `_apps/api` и `infrastructure/` необходимо зафиксировать конкретные библиотеки для ORM,
миграций, фоновых задач, валидации, исходящих HTTP-запросов и стек наблюдаемости (трассировка и
централизованный сбор логов), закрыв открытые пункты из [README](./README.md).

## Решение

1. **Язык, Web и валидация:**
   - **Python `>= 3.15`** + **FastAPI** — основной асинхронный HTTP/ASGI-фреймворк для Merchant API
     и внутренних сервисов (`_apps/api`);
   - **Pydantic v2** (`pydantic` + `pydantic-settings`) — строгие схемы запросов/ответов,
     конфигурация через переменные окружения и сериализация денежных значений (`Decimal`) строго в
     виде строк.
2. **База данных, ORM и миграции:**
   - **PostgreSQL** — источник истины для финансового ядра (`accounts`, `ledger_entries`, `orders`,
     `receipts`, `disputes`, `withdrawals`, `audit_logs`);
   - **SQLAlchemy 2.0** (async) + **asyncpg** — декларативные модели и асинхронный пул соединений с
     явными транзакциями и пессимистичными блокировками (`SELECT ... FOR UPDATE`);
   - **Alembic** — версионируемые миграции схемы БД.
3. **Кэш, распределенные блокировки и очередь задач:**
   - **Redis** — распределенные блокировки (`SET NX PX`), глобальный флаг обслуживания
     (`system:maintenance_mode`), кэш курсов и брокер/бэкенд для очередей;
   - **Celery** — воркеры и планировщик (`celery-beat`) для асинхронной доставки webhooks с
     экспоненциальным backoff (`5с`, `30с`, `2м`, `10м`, `1ч`) и обработки TTL-таймеров ордеров.
4. **Исходящий HTTP-клиент:**
   - **httpx** — асинхронные и синхронные HTTP-запросы к внешним провайдерам курсов и endpoint'ам
     webhooks мерчантов с таймаутами и пробросом `traceparent`.
5. **Observability и логирование:**
   - **OpenTelemetry** — единая инструментация FastAPI, SQLAlchemy, Redis, Celery и httpx с
     экспортом трейсов, метрик и логов по OTLP в `OpenTelemetry Collector`;
   - **ELK Stack** (`Elasticsearch`, `Logstash`, `Kibana`) в `infrastructure/` — прием
     структурированных JSON-логов и OTLP-потоков через `otel-collector` -> `Logstash` ->
     `Elasticsearch` -> `Kibana` с обязательным пробросом `trace_id`, `order_id`, `merchant_id`,
     `trader_id` и маскированием секретов.

## Последствия

- Все миграции схемы БД ведутся строго через `Alembic` в `_apps/api/alembic/`;
- В SQLAlchemy-моделях для денежных полей и курсов разрешены только `Numeric(18, 6)` и
  `Numeric(18, 2)`, сопоставленные с `decimal.Decimal`;
- Локальное окружение разработки, включая `PostgreSQL`, `Redis`, `OpenTelemetry Collector` и
  `ELK Stack`, разворачивается через `infrastructure/docker-compose.yml`.

# P2P Processing API (`_apps/api`)

Backend-сервис платформы P2P-процессинга по QR-кодам (СБП / НСПК) на базе `[MVP]` спецификации.

## Выбор технологического стека

Зафиксировано в [ADR-0001](../../docs/adr/0001-tech-stack-and-ledger.md) и
[ADR-0002](../../docs/adr/0002-backend-stack-and-observability.md):

- **Runtime & Web:** `Python >= 3.15` + `FastAPI`
- **Валидация и настройки:** `Pydantic v2` + `pydantic-settings`
- **База данных и миграции:** `PostgreSQL` + `SQLAlchemy` (async) + `asyncpg` + `Alembic`
- **Кэш, распределенные блокировки и очереди:** `Redis` + `Celery`
- **HTTP-клиент:** `httpx` (webhooks, курсовой шлюз)
- **Объектное хранилище (S3):** `MinIO` + `minio-mc` (`boto3` для загрузки PDF-чеков и генерации
  presigned URL)
- **Observability:** `OpenTelemetry` (OTLP traces/metrics/logs) + `ELK Stack` (`Elasticsearch`,
  `Logstash`, `Kibana`) в [infrastructure/](../../infrastructure/)

## Структура каталогов

```text
_packages/
├── domain/src/p2p_domain/            # Чистая финансовая математика, enums, state machine, QR/PDF, HMAC
└── observability/src/p2p_observability/ # Structured JSON logging и OpenTelemetry (OTLP)

_apps/api/
├── alembic/                 # Миграции Alembic
├── src/p2p_api/
│   ├── api/                 # Роутеры FastAPI (health, Merchant API v1)
│   ├── core/                # Конфигурация приложения (pydantic-settings)
│   ├── db/                  # Async engine, session, модели SQLAlchemy, Redis
│   ├── services/            # Бизнес-сервисы (Ledger, Orders, S3 Storage, Rate Provider, Audit)
│   ├── tasks/               # Celery app и задачи (webhooks, TTL/hold таймеры)
│   └── main.py              # FastAPI entrypoint
└── tests/                   # Интеграционные/API и S3 тесты
```

## Локальный запуск

1. Поднять инфраструктуру (`postgres`, `redis`, `minio`, `minio-mc`, `otel-collector`, `ELK`):

   ```sh
   docker compose -f infrastructure/docker-compose.yml up -d
   ```

2. Применить миграции и запустить API:

   ```sh
   cd _apps/api
   uv run alembic upgrade head
   uv run uvicorn p2p_api.main:app --reload --host 0.0.0.0 --port 8000
   ```

3. Запустить Celery worker и beat:

   ```sh
   cd _apps/api
   uv run celery -A p2p_api.tasks.celery_app:celery_app worker --loglevel=info
   uv run celery -A p2p_api.tasks.celery_app:celery_app beat --loglevel=info
   ```

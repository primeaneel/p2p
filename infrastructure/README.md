# Infrastructure (`infrastructure/`)

Локальный и dev-стенд платформы P2P-процессинга на базе Docker Compose.

## Состав сервисов

- **PostgreSQL 17** (`postgres:5432`) — основная БД финансового ядра (`ledger_entries`, `orders`,
  `audit_logs`);
- **Redis 7.4** (`redis:6379`) — распределенные блокировки (`SET NX PX`), флаг обслуживания
  (`system:maintenance_mode`), кэш курсов и брокер Celery;
- **MinIO (`pgsty/silo` + `pgsty/mc`)** (`minio:9000` S3 API, `:9001` Console) — S3-совместимое
  объектное хранилище PDF-чеков и материалов диспутов (`minio-mc` инициализирует приватный бакет
  `p2p-receipts`);
- **Mock Services** (`mock-services:8090`) — локальные моки внешних интеграций:
  - Курсовой шлюз (`GET/POST /v1/rate/usdt-rub`) для `RateProvider` и тестов проскальзывания;
  - Приемник вебхуков мерчанта (`POST /v1/webhooks/p2p`, `GET /v1/webhooks/events`,
    `POST /v1/webhooks/mode` для проверки ретраев Celery);
  - Мок TRC-20 шлюза выплат (`POST/GET /v1/blockchain/payouts`);
  - Мок Telegram-бота (`POST/GET /v1/telegram/sendMessage`).
- **Backend API & Workers** (`api:8000`, `celery-worker`, `celery-beat`) — приложение `_apps/api` с
  автоматическим применением миграций `alembic upgrade head`;
- **OpenTelemetry Collector** (`otel-collector:4317` gRPC, `:4318` HTTP) — сбор трейсов, метрик и
  логов от FastAPI и Celery;
- **ELK Stack & Observability:**
  - **Elasticsearch** (`elasticsearch:9200`) — хранение индексов `p2p-traces`, `p2p-metrics`,
    `p2p-logs-*`;
  - **Logstash** (`logstash:8080` OTLP JSON HTTP, `logstash:5000` TCP JSON) — прием и маршрутизация
    логов из `otel-collector` в Elasticsearch;
  - **Kibana** (`kibana:5601`) — UI для поиска логов по `trace_id`, `order_id`, `merchant_id`,
    `trader_id` и анализа трейсов;
  - **Prometheus** (`prometheus:9090`) — сбор метрик из `otel-collector` (`:8889`), оценка алертов и
    хранение временных рядов TSDB;
  - **Grafana** (`grafana:3000`) — дашборды телеметрии платформы, SLA таймеров, очередей Celery и
    состояния БД с авто-провижинингом источников данных (`Prometheus`, `Elasticsearch`).

## Запуск

```sh
cp infrastructure/.env.example infrastructure/.env
docker compose -f infrastructure/docker-compose.yml up -d --build
docker compose -f infrastructure/docker-compose.yml exec api uv run --no-sync python ../../infrastructure/mocks/seed_dev.py
```

После запуска:

- API & Swagger: `http://localhost:8000/docs`
- Healthcheck: `http://localhost:8000/health/ready`
- Mock Services: `http://localhost:8090/health` (`http://localhost:8090/v1/rate/usdt-rub`,
  `http://localhost:8090/v1/webhooks/events`)
- MinIO Console: `http://localhost:9001` (`minioadmin` / `minioadmin`)
- Kibana: `http://localhost:5601`
- Elasticsearch: `http://localhost:9200`
- Prometheus: `http://localhost:9090`
- Grafana: `http://localhost:3000` (логин: `admin`, пароль: `admin`)

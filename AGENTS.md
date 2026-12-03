# P2P QR Payment Platform — Agent Guide (MVP)

Корневая инструкция для AI-агентов по навигации, правилам разработки, автоматизации рабочего цикла и
обязательным проверкам в монорепозитории P2P-платформы оплаты QR-кодов (СБП / НСПК) в `RUB` за
`USDT` через сеть независимых трейдеров.

**Иерархия инструкций (сначала прочитай профильный `AGENTS.md`):**

- [_apps/api/AGENTS.md](./_apps/api/AGENTS.md) — backend-сервис (`FastAPI`, `SQLAlchemy`, `Alembic`,
  `Celery`, `Redis`, `OpenAPI codegen`);
- [_apps/web/AGENTS.md](./_apps/web/AGENTS.md) — frontend-приложение (`Next.js 16`, `React 19`,
  `Orval`, `TanStack Query v5`, `i18next`);
- [_packages/domain/AGENTS.md](./_packages/domain/AGENTS.md) — чистое доменное ядро `p2p_domain` без
  I/O (`Decimal`-математика, FSM, QR/PDF, криптография, TRC-20);
- [_packages/rates/AGENTS.md](./_packages/rates/AGENTS.md) — фоновый Bybit WebSocket стример,
  кэширование в Redis и получение котировок `p2p_rates`;
- [_packages/storage/AGENTS.md](./_packages/storage/AGENTS.md) — асинхронное S3/MinIO хранилище
  чеков и вложений споров `p2p_storage`;
- [_packages/observability/AGENTS.md](./_packages/observability/AGENTS.md) — JSON-логирование с
  редакцией секретов и OpenTelemetry (`p2p_observability`);
- [_packages/ui/AGENTS.md](./_packages/ui/AGENTS.md) — библиотека UI-компонентов `@p2p/ui`
  (`Liquid Glass`, `Tailwind v4`, `Radix UI`).

**Документация автоматизации и планирования:**

- [docs/AGENT_AUTOMATION.md](./docs/AGENT_AUTOMATION.md) — регламент автоматизации разработки
  агентом (SDLC-цикл, маршрутизация задач, OpenAPI/Orval codegen, проверки CI и работа в
  изолированной среде);
- [docs/FRONTEND_MVP_ROADMAP.md](./docs/FRONTEND_MVP_ROADMAP.md) — пошаговый playbook реализации
  Frontend MVP для сканирования QR-кода и оплаты трейдером.

---

## 1. Карта репозитория

- `_apps/api/` — основной backend-сервис (`Python >= 3.15`, `FastAPI`, `SQLAlchemy 2.0`, `Alembic`,
  `Celery`, `Redis`);
- `_apps/web/` — клиентское веб-приложение (`Next.js 16`, `React 19`, `TypeScript`, `Vitest`,
  `Playwright`);
- `_packages/domain/` — переиспользуемая доменная библиотека `p2p_domain` (zero-I/O);
- `_packages/rates/` — библиотека работы с котировками `p2p_rates` (Bybit WebSocket streamer, Redis
  cache, `RateProvider`);
- `_packages/storage/` — библиотека объектного хранилища `p2p_storage` (`S3ReceiptStorage`);
- `_packages/observability/` — переиспользуемая библиотека структурных логов и OpenTelemetry
  `p2p_observability`;
- `_packages/ui/` — UI-кит `@p2p/ui` (`Liquid Glass`, `Radix UI`, `Tailwind CSS v4`);
- `infrastructure/` — `docker-compose.dev.yml`, `nginx/`, `mocks/`, `otel/`, `prometheus/`,
  `grafana/`, `logstash/`, `gunicorn_conf.py`;
- `docs/` — документация автоматизации разработки агентом и roadmap реализации;
- Корневые конфиги: `Makefile`, `pyproject.toml` (`uv` workspace
  `members = ["_apps/*", "_packages/*"]`, `exclude = ["_apps/web", "_packages/ui"]`),
  `pnpm-workspace.yaml` (`packages = ["_apps/*", "_packages/*"]`), `package.json` (`oxlint`,
  `oxfmt`, `commitlint`, `husky`, `lint-staged`), `ruff.toml`, `ty.toml`, `pytest.toml`,
  `oxfmt.config.ts`, `oxlint.config.ts`.

---

## 2. Критические инварианты (Zero-Tolerance Rules)

1. **Денежная математика и JSON:** только `decimal.Decimal` из `str` (`USDT` — 6 знаков, `RUB` — 2
   знака, `ROUND_HALF_UP`). Никаких `float`/`number` в финансовых полях API и расчётах.
2. **Double-Entry Ledger:** изменения баланса `Account` допускаются **только** через
   `services/ledger.py:post_transaction(...)` со сбалансированной проводкой
   (`SUM(DEBIT) == SUM(CREDIT)`, строки `> 0`, уникальные `idempotency_key`).
3. **Канонический порядок блокировок:** Redis `order:lock:{order_id}` -> `orders` (`FOR UPDATE`) ->
   `users` / `traders` (`FOR UPDATE`) -> `accounts` (`ORDER BY id ASC FOR UPDATE`).
4. **FSM и безопасность:** переходы ордеров валидируются через `p2p_domain.state_machine`,
   уникальность QR обеспечивается по `SHA-256` (`409 QR_DUPLICATE`), секреты/токены/пароли/коды 2FA
   никогда не попадают в логи (`p2p_observability.logging.sanitize_payload`).
5. **Разделение слоёв:** бизнес-логика без I/O — в `_packages/domain`, I/O-адаптеры — в
   `_packages/*` или `_apps/api/services/`, HTTP-транспорт — в `_apps/api/api/`, UI-примитивы — в
   `_packages/ui`.

---

## 3. Порядок работы агента

1. Прочитай локальный `AGENTS.md` для целевого каталога в `_apps/*` или `_packages/*`.
2. Для сквозных и автоматизируемых сценариев сверься с
   [docs/AGENT_AUTOMATION.md](./docs/AGENT_AUTOMATION.md) (и
   [docs/FRONTEND_MVP_ROADMAP.md](./docs/FRONTEND_MVP_ROADMAP.md) при работе над UI).
3. При изменении API-роутов или схем Pydantic обязательно синхронизируй OpenAPI, Python-клиент и
   Orval-хуки через `make codegen` и проверь дрейф флагом `--check`.
4. При изменении ORM-моделей создай миграцию Alembic и проверь единственный `head`.
5. Перед ответом пользователю прогони проверки для затронутых пакетов и отформатируй изменения.

---

## 4. Команды проверки и правила коммитов

Основные команды определены в [Makefile](./Makefile) и выполняются в CI
([.github/workflows/ci.yml](./.github/workflows/ci.yml)):

```sh
make format     # pnpm exec oxfmt --write . && uv run --all-packages ruff format .
make lint       # pnpm exec oxlint . && uv run --all-packages ruff check .
make typecheck  # uv run --all-packages ty check
make test       # uv run --all-packages pytest
make codegen    # uv run --no-sync python -m p2p_api.codegen && pnpm --filter web codegen
```

Проверка консистентности миграций Alembic (как в CI):

```sh
cd _apps/api && uv run --no-sync alembic heads && uv run --no-sync alembic branches
```

> [!NOTE]
> **Офлайн / изолированная среда:** используй `uv run --no-sync --all-packages ...` для `ruff`,
> `ty`, `pytest`. Для Node/TS-пакетов при недоступности внешнего pnpm-store запускай бинари напрямую
> (например, `./_apps/web/node_modules/.bin/tsc -p _apps/web/tsconfig.json --noEmit`) либо проверяй
> точечные каталоги (`pnpm exec oxfmt --check _apps/web`, `pnpm exec oxlint _apps/web`). `oxfmt`
> форматирует в том числе `*.md` (`printWidth = 100`, `proseWrap = "always"`).

**Правила коммитов ([commitlint.config.ts](./commitlint.config.ts)):**

- Conventional Commits: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`,
  `chore`, `revert`;
- Непустые `type` и `subject`, максимальная длина заголовка — `100` символов.

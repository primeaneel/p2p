# P2P QR Payment Platform — Agent Guide (MVP)

Корневая инструкция для AI-агентов по навигации, правилам разработки, границам MVP и обязательным
проверкам в репозитории P2P-платформы оплаты QR-кодов (СБП / НСПК) в `RUB` за `USDT` через сеть
независимых трейдеров.

**Иерархия инструкций (сначала прочитай профильный `AGENTS.md`):**

- [_apps/api/AGENTS.md](./_apps/api/AGENTS.md) — backend-сервис (`FastAPI`, `SQLAlchemy`, `Alembic`,
  `Celery`, `Redis`, `OpenAPI codegen`);
- [_packages/domain/AGENTS.md](./_packages/domain/AGENTS.md) — чистое доменное ядро `p2p_domain` без
  I/O (`Decimal`-математика, FSM, QR/PDF, криптография, TRC-20);
- [_packages/rates/AGENTS.md](./_packages/rates/AGENTS.md) — фоновый Bybit WebSocket стример,
  кэширование в Redis и получение котировок `p2p_rates`;
- [_packages/storage/AGENTS.md](./_packages/storage/AGENTS.md) — асинхронное S3/MinIO хранилище
  чеков и вложений споров `p2p_storage`;
- [_packages/observability/AGENTS.md](./_packages/observability/AGENTS.md) — JSON-логирование с
  редакцией секретов и OpenTelemetry (`p2p_observability`).

**Проектная документация MVP (Source of Truth):**

- [docs/STYLEGUIDE.md](./docs/STYLEGUIDE.md) — критические финансовые инварианты (Zero-Tolerance),
  порядок блокировок, стандарты кода и чек-лист перед завершением задачи;
- [docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md) — продуктовая модель (`user` / `trader` / `admin`),
  Core Flow, границы MVP и стек;
- [docs/STATE_MACHINE.md](./docs/STATE_MACHINE.md) — конечный автомат ордера, таймеры, вердикты
  арбитража и эффекты переходов;
- [docs/DATA_MODEL.md](./docs/DATA_MODEL.md) — схема БД, проводки Double-Entry Ledger, Redis-локи,
  формулы расчетов и параметры по умолчанию;
- [docs/API_CONTRACTS.md](./docs/API_CONTRACTS.md) — контракты внутреннего REST API (Auth, User,
  Trader, Wallet, Admin), идемпотентность и коды ошибок.

---

## 1. Карта репозитория

- `_apps/api/` — основной backend-сервис (`Python >= 3.15`, `FastAPI`, `SQLAlchemy 2.0`, `Alembic`,
  `Celery`, `Redis`);
- `_packages/domain/` — переиспользуемая доменная библиотека `p2p_domain` (zero-I/O);
- `_packages/rates/` — библиотека работы с котировками `p2p_rates` (Bybit WebSocket streamer, Redis
  cache, RateProvider);
- `_packages/storage/` — библиотека объектного хранилища `p2p_storage` (S3/MinIO presigned URLs и
  чеки);
- `_packages/observability/` — переиспользуемая библиотека структурных логов и OpenTelemetry
  `p2p_observability`;
- `infrastructure/` — `docker-compose.yml` (`PostgreSQL 17`, `Redis 7.4`, `MinIO`, `ELK`,
  `OTel Collector`, `Prometheus`, `Grafana`, `mock-services`) и `gunicorn_conf.py`;
- `docs/` — нормативная проектная документация целевого MVP;
- Корневые конфиги: `Makefile`, `pyproject.toml` (`uv` workspace
  `members = ["_apps/*", "_packages/*"]`), `package.json` (`pnpm` tooling: `oxlint`, `oxfmt`,
  `commitlint`, `husky`, `lint-staged`), `ruff.toml`, `ty.toml`, `pytest.toml`, `oxfmt.config.ts`,
  `oxlint.config.ts`. _(Примечание: JS/TS-пакеты в `_packages/` сейчас отсутствуют; `pnpm` управляет
  корневыми dev-инструментами.)_

---

## 2. Source of Truth и текущий статус реализации

> [!IMPORTANT]
> **Целевая спецификация (`docs/`) и статус готовности MVP:** Архитектура MVP (`user` / `trader` /
> `admin`, счета `user_available` / `user_frozen` / `trader_available` / `trader_frozen`,
> JWT-аутентификация с 2FA TOTP, апелляции трейдеров по чекам, Bybit WebSocket стример и
> Redis-кэширование котировок, S3-хранилище чеков) полностью реализована. Вспомогательные
> legacy-классы мерчантов изолированы и сохранены исключительно для совместимости со старыми
> миграциями. При разработке и рефакторинге опирайся на `docs/` и профильный `AGENTS.md`.

---

## 3. Порядок работы агента

1. **Определи зону изменений и прочитай локальный `AGENTS.md`:**
   - Бизнес-математика, FSM, QR, PDF, крипта, TRC-20 ->
     [_packages/domain/AGENTS.md](./_packages/domain/AGENTS.md);
   - Котировки, Bybit WebSocket стример, Redis-кэш курсов ->
     [_packages/rates/AGENTS.md](./_packages/rates/AGENTS.md);
   - Хранение чеков и вложений споров в S3 / MinIO ->
     [_packages/storage/AGENTS.md](./_packages/storage/AGENTS.md);
   - Логирование, маскирование секретов, OTel ->
     [_packages/observability/AGENTS.md](./_packages/observability/AGENTS.md);
   - API-роуты, БД, миграции, Celery, Redis, OpenAPI ->
     [_apps/api/AGENTS.md](./_apps/api/AGENTS.md).
2. **Сверяйся с нужным документом по типу задачи:**
   - Скоуп MVP и отказ от лишних сущностей -> [docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md);
   - Финансовые инварианты, блокировки, стиль кода -> [docs/STYLEGUIDE.md](./docs/STYLEGUIDE.md);
   - Статусы заявок, таймеры, re-route, вердикты споров ->
     [docs/STATE_MACHINE.md](./docs/STATE_MACHINE.md);
   - Таблицы БД, проводки леджера, Redis-ключи, округления, дефолты ->
     [docs/DATA_MODEL.md](./docs/DATA_MODEL.md);
   - Эндпоинты, заголовки, JSON-схемы, HTTP-статусы и `error.code` ->
     [docs/API_CONTRACTS.md](./docs/API_CONTRACTS.md).
3. **Соблюдай Zero-Tolerance Rules ([docs/STYLEGUIDE.md](./docs/STYLEGUIDE.md)):**
   - Только `decimal.Decimal` из `str` (строковый JSON, запрет `FLOAT`/`number`);
   - Изменения баланса только сбалансированной проводкой в `ledger_entries`
     (`SUM(DEBIT) == SUM(CREDIT)`, строки `> 0`);
   - Порядок блокировок: Redis `order:lock:{order_id}` -> `orders` (`FOR UPDATE`) -> `users`
     (`FOR UPDATE`) -> `accounts` (`ORDER BY id ASC FOR UPDATE`);
   - Обязательные `Idempotency-Key`, `SHA-256` уникальность QR (`409 QR_DUPLICATE`), запрет
     логирования секретов/токенов/кодов 2FA.
4. **Синхронизируй производные артефакты:**
   - При изменении API-роутов или Pydantic-схем запусти `make codegen` и проверь `--check`;
   - При изменении ORM-моделей создай миграцию Alembic и проверь единственный `head`.
5. **Обязательно прогони проверки перед ответом пользователю.**

---

## 4. Команды проверки и правила коммитов

Основные команды определены в [Makefile](./Makefile) и выполняются в CI
([.github/workflows/ci.yml](./.github/workflows/ci.yml)):

```sh
make format     # pnpm exec oxfmt --write . && uv run --all-packages ruff format .
make lint       # pnpm exec oxlint . && uv run --all-packages ruff check .
make typecheck  # uv run --all-packages ty check
make test       # uv run --all-packages pytest
make codegen    # uv run --no-sync python -m p2p_api.codegen
```

Проверка консистентности миграций Alembic (как в CI):

```sh
cd _apps/api && uv run --no-sync alembic heads && uv run --no-sync alembic branches
```

> [!NOTE]
> **Офлайн / изолированная среда (`uv run --no-sync`):** Если `uv run` пытается обратиться к PyPI
> (например, в изолированной среде без сети или после правки `pyproject.toml` без синхронизации
> сети), используй `uv run --no-sync --all-packages ...` для `ruff`, `ty`, `pytest`, и
> `pnpm exec oxfmt` / `pnpm exec oxlint` отдельно. `oxfmt` форматирует в том числе `*.md`
> (`printWidth = 100`, `proseWrap = "always"`).

**Правила коммитов ([commitlint.config.ts](./commitlint.config.ts)):**

- Conventional Commits: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`,
  `chore`, `revert`;
- Непустые `type` и `subject`, максимальная длина заголовка — `100` символов.

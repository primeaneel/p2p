# Документация по автоматизации разработки AI-агентом

Руководство описывает стандартный автономный цикл разработки, правила маршрутизации задач между
пакетами монорепозитория, автоматическую синхронизацию контрактов (OpenAPI / Orval / Alembic) и
матрицу обязательных проверок для AI-агентов и субагентов.

---

## 1. Архитектура воркспейсов и граф зависимостей

Репозиторий объединяет два менеджера пакетов поверх единой структуры `_apps/*` и `_packages/*`:

- **Python (`uv` workspace, [pyproject.toml](../pyproject.toml)):**
  `members = ["_apps/*", "_packages/*"]`, `exclude = ["_apps/web", "_packages/ui"]`;
- **Node.js / TypeScript (`pnpm` workspace, [pnpm-workspace.yaml](../pnpm-workspace.yaml)):**
  `packages = ["_apps/*", "_packages/*"]`.

```text
_packages/domain (zero I/O)
   ├──▶ _packages/rates ──┐
   │                      ├──▶ _apps/api ──(OpenAPI 3.1)──▶ _apps/web
   └──▶ _packages/storage ┘         ▲                            ▲
_packages/observability ────────────┘                            │
                                                           _packages/ui (@p2p/ui)
```

### Матрица маршрутизации задач (Task Routing)

Перед редактированием кода агент **обязан** прочитать профильный `AGENTS.md` для целевого каталога:

| Область изменений                                             | Пакет / путь              | Профильный `AGENTS.md`                                                    | Допустимые зависимости                                       |
| :------------------------------------------------------------ | :------------------------ | :------------------------------------------------------------------------ | :----------------------------------------------------------- |
| Финансовая математика, FSM, QR, PDF, TOTP, TRC-20, Crypto Pay | `_packages/domain`        | [_packages/domain/AGENTS.md](../_packages/domain/AGENTS.md)               | Только stdlib + крипто/QR/PDF/tronpy (без сетевого и БД I/O) |
| Котировки `USDT/RUB`, Bybit WebSocket, Redis-кэш курсов       | `_packages/rates`         | [_packages/rates/AGENTS.md](../_packages/rates/AGENTS.md)                 | `p2p-domain`, `httpx`, `redis`, `tenacity`, `websockets`     |
| S3 / MinIO, загрузка чеков и вложений, presigned URL          | `_packages/storage`       | [_packages/storage/AGENTS.md](../_packages/storage/AGENTS.md)             | `boto3` (обязательно через `asyncio.to_thread`)              |
| JSON-логи, санитизация секретов, OpenTelemetry (OTLP)         | `_packages/observability` | [_packages/observability/AGENTS.md](../_packages/observability/AGENTS.md) | `opentelemetry-*`                                            |
| Backend REST API, сервисы, леджер, БД, миграции, Celery       | `_apps/api`               | [_apps/api/AGENTS.md](../_apps/api/AGENTS.md)                             | Все Python `_packages/*`                                     |
| UI-кит `@p2p/ui` (Liquid Glass, Tailwind v4, Radix UI)        | `_packages/ui`            | [_packages/ui/AGENTS.md](../_packages/ui/AGENTS.md)                       | Только React/Radix/UI-утилиты (без API и i18n)               |
| Клиент Next.js 16, FSD-слои, маршруты, Orval-хуки, E2E        | `_apps/web`               | [_apps/web/AGENTS.md](../_apps/web/AGENTS.md)                             | `@p2p/ui`, `@generated/*`, `axios`, `react-query`, `i18next` |

---

## 2. Автономный цикл разработки агента (Autonomous SDLC Loop)

Для любой нетривиальной задачи агент выполняет 6 детерминированных фаз:

1. **Discover & Route:** определить затронутые пакеты и прочитать соответствующие `AGENTS.md`.
   Локализовать символы через `git grep` / `grep`, не вычитывая лишние файлы целиком.
2. **Contract & Invariant Check:**
   - Для Python-бэкенда: проверить влияние на `OrderStatus`, `AccountType`, `ledger.py`, порядок
     блокировок (`Redis -> Order -> User/Trader -> Account ORDER BY id ASC`) и схемы Pydantic;
   - Для Frontend: проверить наличие нужных типов и хуков в `_apps/web/generated/`.
3. **Implement (Bottom-Up по графу зависимостей):**
   1. Чистая логика / статусы / валидаторы -> `_packages/domain`;
   2. Адаптеры котировок / S3 / телеметрии -> `_packages/{rates,storage,observability}`;
   3. Сервисы, роуты, миграции -> `_apps/api`;
   4. Синхронизация контракта (`make codegen`);
   5. UI-примитивы -> `_packages/ui`;
   6. Клиентские фичи, views, страницы -> `_apps/web`.
4. **Artifact Synchronization:**
   - При правке `_apps/api/src/p2p_api/api/` -> запустить `make codegen` и `--check`;
   - При правке `_apps/api/src/p2p_api/db/models.py` -> создать миграцию Alembic и проверить
     `heads`/`branches`.
5. **Verify (CI Parity):** прогнать линтеры, форматеры, typecheck и тесты по матрице из раздела 5.
6. **Clean Diff & Report:** убедиться, что не затронуты несвязанные файлы, и указать в отчёте только
   фактически выполненные проверки и их результаты.

---

## 3. Автоматизация синхронизации контрактов (`make codegen`)

Единым источником истины для HTTP-контрактов является приложение FastAPI (`_apps/api`).

```text
_apps/api/src/p2p_api/api/{v1/*,schemas/*,openapi.py}
   │
   ▼  uv run --no-sync python -m p2p_api.codegen
   ├──▶ _apps/api/generated/openapi.json   (OpenAPI 3.1 схема)
   └──▶ _apps/api/generated/client.py      (Python httpx-клиент P2PApiClient)
           │
           ▼  pnpm --filter web codegen  (orval --config ./orval.config.ts)
           ├──▶ _apps/web/generated/endpoints/*  (TanStack Query v5 хуки)
           └──▶ _apps/web/generated/model/*      (TypeScript-интерфейсы)
```

### Обязательные команды при изменении API

```sh
# 1. Полная регенерация OpenAPI, Python-клиента и Orval-хуков
make codegen

# 2. Проверка отсутствия дрейфа между кодом FastAPI и _apps/api/generated/
uv run --no-sync python -m p2p_api.codegen --check

# 3. Проверка сгенерированного TypeScript-клиента во фронтенде
./_apps/web/node_modules/.bin/tsc -p _apps/web/tsconfig.json --noEmit
```

**Запрещено:** вручную править файлы внутри `_apps/api/generated/` и `_apps/web/generated/`.
Дополнительный тестовый страж — `_apps/api/tests/test_codegen.py`.

---

## 4. Автоматизация работы с БД и миграциями Alembic

При изменении SQLAlchemy-моделей в `_apps/api/src/p2p_api/db/models.py`:

1. Используй типы точности и соглашение именования из `p2p_api.db.base`: `USDT_NUMERIC`
   (`Numeric(20, 6)`), `RUB_NUMERIC` (`Numeric(16, 2)`), `RATE_NUMERIC` (`Numeric(18, 6)`),
   `JSONB_VARIANT`, `NAMING_CONVENTION`, `TimestampMixin`.
2. Создай ревизию в `_apps/api/alembic/versions/` со сквозным номером (`0007_...`).
3. Для таблиц `ledger_entries` и `audit_logs` сохраняй инвариант append-only (запрет `UPDATE` /
   `DELETE` триггером `prevent_append_only_mutation()` в PostgreSQL).
4. Проверь линейность дерева миграций (в CI это обязательный шаг):

```sh
cd _apps/api
uv run --no-sync alembic heads      # должен быть ровно 1 head
uv run --no-sync alembic branches   # вывод должен быть пустым
```

---

## 5. Матрица проверок и паритет с CI

Все команды ниже соответствуют [Makefile](../Makefile) и
[.github/workflows/ci.yml](../.github/workflows/ci.yml):

| Контур                      | Форматирование                                               | Линтинг                                             | Проверка типов                                                                | Тесты / Сборка                                                                      |
| :-------------------------- | :----------------------------------------------------------- | :-------------------------------------------------- | :---------------------------------------------------------------------------- | :---------------------------------------------------------------------------------- |
| **Python (весь workspace)** | `uv run --no-sync --all-packages ruff format --check .`      | `uv run --no-sync --all-packages ruff check .`      | `uv run --no-sync --all-packages ty check`                                    | `uv run --no-sync --all-packages pytest`                                            |
| **Python (точечно)**        | `uv run --no-sync --all-packages ruff format --check <path>` | `uv run --no-sync --all-packages ruff check <path>` | `uv run --no-sync --all-packages ty check`                                    | `uv run --no-sync --all-packages pytest <path>`                                     |
| **`_apps/web`**             | `pnpm exec oxfmt --check _apps/web`                          | `pnpm exec oxlint _apps/web`                        | `./_apps/web/node_modules/.bin/tsc -p _apps/web/tsconfig.json --noEmit`       | `pnpm --filter web test` / `pnpm --filter web build` / `pnpm --filter web test:e2e` |
| **`_packages/ui`**          | `pnpm exec oxfmt --check _packages/ui`                       | `pnpm exec oxlint _packages/ui`                     | `./_packages/ui/node_modules/.bin/tsc -p _packages/ui/tsconfig.json --noEmit` | —                                                                                   |
| **Документация (`*.md`)**   | `pnpm exec oxfmt --write <file.md>`                          | —                                                   | —                                                                             | Проверка относительных ссылок                                                       |
| **Docker Compose**          | —                                                            | —                                                   | —                                                                             | `docker compose -f infrastructure/docker-compose.dev.yml config > /dev/null`        |

### Работа в офлайн / sandbox-среде

- **Python (`uv`):** всегда добавляй флаг `--no-sync` (`uv run --no-sync --all-packages ...`), чтобы
  `uv` не обращался к PyPI при отсутствии сети.
- **Node / pnpm:**
  - Если `pnpm-lock.yaml` не совпадает с `package.json` в офлайне, `pnpm exec` / `pnpm --filter`
    может попытаться выполнить автоустановку (`verifyDepsBeforeRun`) и упасть без сети. В таком
    случае обновляй lockfile либо запускай бинари напрямую из `./node_modules/.bin/`,
    `./_apps/web/node_modules/.bin/`, `./_packages/ui/node_modules/.bin/`.
  - При проверке форматирования учитывай, что в `_packages/ui/src/components/glass/` могут быть
    предсуществующие замечания `oxlint`/`oxfmt`; проверяй точечно те пути, которые редактировал.

---

## 6. Протокол оркестрации и параллельного делегирования

При выполнении крупных сквозных задач (например, добавление новой фичи от БД до UI):

1. **Последовательный критический путь (Contract Barrier):**
   `domain -> api (schemas/routes) -> make codegen -> web (Orval hooks)`. Нельзя запускать
   параллельно разработку UI-слоя в `_apps/web` и правку API-схем в `_apps/api` до выполнения
   `make codegen`, иначе фронтенд будет использовать устаревшие модели.
2. **Параллельное разделение после барьера:**
   - **Subagent A (`backend-worker`):** бизнес-логика в `_packages/domain` + сервисы/тесты в
     `_apps/api`;
   - **Subagent B (`ui-worker`):** переиспользуемые примитивы в `_packages/ui` (без привязки к API);
   - **Subagent C (`web-worker`, после `make codegen`):** фичи, views, локализация `ru`/`en` и
     Vitest/Playwright тесты в `_apps/web`;
   - **Subagent D (`verifier`):** независимый прогон `ruff`, `ty`, `pytest`, `oxlint`, `oxfmt`,
     `tsc`, `vitest`.
3. **Изоляция рабочих деревьев:** если два агента одновременно редактируют файлы в одном контуре или
   запускают сборку, используйте отдельные worktree (`share` / `branch`) и сводите изменения
   последовательно через `make codegen` и общий прогон тестов.

---

## 7. Git Hooks и требования к коммитам

В репозитории настроены хуки `.husky/pre-commit` (`lint-staged.config.ts`) и `.husky/commit-msg`
(`commitlint.config.ts`):

- **Pre-commit (`lint-staged`):**
  - `*.ts` -> `oxfmt --write`, `oxlint --fix`;
  - `*.{json,jsonc,md,mdx,yml,yaml,toml,html}` -> `oxfmt --write`;
  - `*.py` -> `uv run ruff format`, `uv run ruff check --fix`, `uv lock`, `uv run ty check`,
    `uv run pytest`.
- **Commitlint:**
  - Формат: `<type>(<optional-scope>): <subject>` (Conventional Commits);
  - Разрешённые `type`: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`,
    `chore`, `revert`;
  - Ограничения: непустые `type` и `subject`, длина заголовка `<= 100` символов.

---

## 8. Чек-лист приёмки (Definition of Done) и частые ошибки

### Чек-лист перед завершением задачи агентом

- [ ] Прочитан профильный `AGENTS.md` каждого изменённого пакета;
- [ ] Денежные суммы и ставки используют только `Decimal` / строковый JSON (никаких `float`);
- [ ] Изменения балансов идут только через `ledger.py:post_transaction` с соблюдением порядка локов;
- [ ] Секреты и токены не попадают в логи (`sanitize_payload`);
- [ ] При правке API выполнен `make codegen` и `--check` прошёл без ошибок;
- [ ] При правке моделей добавлена миграция Alembic с единственным `head`;
- [ ] Выполнены проверки `ruff`, `ty`, `pytest` (для Python) и `oxlint`, `oxfmt`, `tsc`, `vitest`
      (для JS/TS), и в финальном ответе отражены реальные результаты без приписок.

### Частые ошибки, которых следует избегать

1. **Числовые суммы в JSON:** бэкенд отклоняет `number` через `StrictDecimal` / `StrictAmountRub` —
   на фронтенде всегда передавайте и отображайте суммы как строки (`"1500.00"`).
2. **Naive `datetime` в SQLite-тестах:** `session` в тестовой среде использует SQLite, который
   возвращает naive `datetime`; всегда нормализуйте через `utcnow()` / `_as_utc()`.
3. **Hydration mismatch в Next.js 16:** чтение `localStorage` в теле рендера или через `useEffect` +
   `setState` ломает SSR; используйте `React.useSyncExternalStore` (как в
   [auth-provider.tsx](../_apps/web/src/app/providers/auth-provider.tsx)).
4. **Недостающий `Idempotency-Key`:** мутации создания/оплаты ордера на бэкенде идемпотентны; при
   повторных вызовах используйте [mutator.ts](../_apps/web/src/shared/api/mutator.ts), который
   автоматически добавляет `Idempotency-Key` для `POST`/`PUT`/`PATCH`.

# P2P Processing Platform — Agent Guide

Корневая инструкция для AI-агентов по навигации, правилам разработки и обязательным проверкам в
репозитории платформы P2P-процессинга по QR-кодам (СБП / НСПК).

**Связанные документы:**

- [docs/STYLEGUIDE.md](./docs/STYLEGUIDE.md) — критические финансовые инварианты (Zero-Tolerance),
  стандарты кода и чек-лист перед завершением задачи;
- [docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md) — функциональная структура, роли и границы релизов
  (`[MVP]`, `[V2]`, `[V3]`);
- [docs/STATE_MACHINE.md](./docs/STATE_MACHINE.md) — конечный автомат ордера, таймеры и эффекты
  переходов;
- [docs/DATA_MODEL.md](./docs/DATA_MODEL.md) — схема БД, проводки Double-Entry Ledger и формулы
  расчетов;
- [docs/API_CONTRACTS.md](./docs/API_CONTRACTS.md) — контракты Merchant API, webhooks и коды ошибок;
- [docs/adr/README.md](./docs/adr/README.md) — журнал архитектурных решений (ADR).

---

## 1. Карта репозитория

- `_apps/` — исполняемые приложения и сервисы (включая `_apps/api/` на Python `>= 3.15` и
  `FastAPI`);
- `_packages/` — переиспользуемые библиотеки внутри монорепозитория (`_packages/*/src` для Python и
  workspace-пакеты `pnpm`);
- `infrastructure/` — инфраструктурные конфигурации и окружение;
- `docs/` — нормативная и проектная документация.

---

## 2. Порядок работы агента

Перед внесением изменений в код или контракты:

1. Проверь скоуп релиза в [docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md): текущий фокус разработки —
   `[MVP]`. Не добавляй функциональность `[V2]`/`[V3]` без явного запроса.
2. Сверься с обязательными правилами в [docs/STYLEGUIDE.md](./docs/STYLEGUIDE.md) (Zero-Tolerance
   Rules, запрет `FLOAT`, Double-Entry Ledger, транзакционные блокировки, идемпотентность).
3. Для любой логики, меняющей статусы заявок, балансы, курсы или API, сверяйся с
   [docs/STATE_MACHINE.md](./docs/STATE_MACHINE.md), [docs/DATA_MODEL.md](./docs/DATA_MODEL.md) и
   [docs/API_CONTRACTS.md](./docs/API_CONTRACTS.md).
4. После правок обязательно прогони проверки перед ответом пользователю.

---

## 3. Обязательные команды проверки

Все команды описаны в [Makefile](./Makefile) и запускаются в CI
([.github/workflows/ci.yml](./.github/workflows/ci.yml)):

```sh
make format     # oxfmt --write . && ruff format .
make lint       # oxlint . && ruff check .
make typecheck  # uv run --all-packages ty check
make test       # uv run --all-packages pytest
```

**Правила коммитов ([commitlint.config.ts](./commitlint.config.ts)):**

- Используется Conventional Commits (`feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`,
  `build`, `ci`, `chore`, `revert`);
- Максимальная длина заголовка — `100` символов, непустые `type` и `subject`.

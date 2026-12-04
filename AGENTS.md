# P2P QR Payment Platform — Agent Guide (MVP)

Root guide for AI agents covering repository navigation, development rules, workflow automation, and
mandatory checks in the monorepo for a P2P QR payment platform (SBP / NSPK) settling `RUB` for
`USDT` through a network of independent traders.

**Instruction hierarchy (read the target package's `AGENTS.md` first):**

- [_apps/api/AGENTS.md](./_apps/api/AGENTS.md) — backend service (`FastAPI`, `SQLAlchemy`,
  `Alembic`, `Celery`, `Redis`, `OpenAPI codegen`);
- [_apps/web/AGENTS.md](./_apps/web/AGENTS.md) — frontend application (`Next.js 16`, `React 19`,
  `Orval`, `TanStack Query v5`, `i18next`);
- [_packages/domain/AGENTS.md](./_packages/domain/AGENTS.md) — pure domain core `p2p_domain` with
  zero I/O (`Decimal` math, FSM, QR/PDF, cryptography, TRC-20);
- [_packages/rates/AGENTS.md](./_packages/rates/AGENTS.md) — background Bybit WebSocket streamer,
  Redis caching, and rate lookup (`p2p_rates`);
- [_packages/storage/AGENTS.md](./_packages/storage/AGENTS.md) — async S3/MinIO storage for receipts
  and dispute attachments (`p2p_storage`);
- [_packages/observability/AGENTS.md](./_packages/observability/AGENTS.md) — JSON logging with
  secret redaction and OpenTelemetry (`p2p_observability`);
- [_packages/ui/AGENTS.md](./_packages/ui/AGENTS.md) — UI component library `@p2p/ui`
  (`Liquid Glass`, `Tailwind v4`, `Radix UI`).

**Automation & planning docs:**

- [docs/AGENT_AUTOMATION.md](./docs/AGENT_AUTOMATION.md) — agent development automation rules (SDLC
  loop, task routing, OpenAPI/Orval codegen, CI checks, and isolated environments);
- [docs/FRONTEND_MVP_ROADMAP.md](./docs/FRONTEND_MVP_ROADMAP.md) — step-by-step playbook for the
  Frontend MVP (QR scanning and trader payment flows).

---

## 1. Repository Map

- `_apps/api/` — main backend service (`Python >= 3.15`, `FastAPI`, `SQLAlchemy 2.0`, `Alembic`,
  `Celery`, `Redis`);
- `_apps/web/` — client web application (`Next.js 16`, `React 19`, `TypeScript`, `Vitest`,
  `Playwright`);
- `_packages/domain/` — reusable domain library `p2p_domain` (zero-I/O);
- `_packages/rates/` — exchange rate library `p2p_rates` (Bybit WebSocket streamer, Redis cache,
  `RateProvider`);
- `_packages/storage/` — object storage library `p2p_storage` (`S3ReceiptStorage`);
- `_packages/observability/` — reusable structured logging and OpenTelemetry library
  `p2p_observability`;
- `_packages/ui/` — UI kit `@p2p/ui` (`Liquid Glass`, `Radix UI`, `Tailwind CSS v4`);
- `infrastructure/` — `docker-compose.dev.yml`, `nginx/`, `mocks/`, `otel/`, `prometheus/`,
  `grafana/`, `logstash/`, `gunicorn_conf.py`;
- `docs/` — agent automation documentation and implementation roadmap;
- Root configs: `Makefile`, `pyproject.toml` (`uv` workspace `members = ["_apps/*", "_packages/*"]`,
  `exclude = ["_apps/web", "_packages/ui"]`), `pnpm-workspace.yaml`
  (`packages = ["_apps/*", "_packages/*"]`), `package.json` (`oxlint`, `oxfmt`, `commitlint`,
  `husky`, `lint-staged`), `ruff.toml`, `ty.toml`, `pytest.toml`, `oxfmt.config.ts`,
  `oxlint.config.ts`.

---

## 2. Critical Invariants (Zero-Tolerance Rules)

1. **Monetary math & JSON:** only `decimal.Decimal` from `str` (`USDT` — 6 decimal places, `RUB` — 2
   decimal places, `ROUND_HALF_UP`). Never use `float`/`number` in financial API fields or
   calculations.
2. **Double-Entry Ledger:** `Account` balance mutations are allowed **only** through
   `services/ledger.py:post_transaction(...)` with a balanced entry (`SUM(DEBIT) == SUM(CREDIT)`,
   positive line amounts `> 0`, unique `idempotency_key`).
3. **Canonical lock order:** Redis `order:lock:{order_id}` -> `orders` (`FOR UPDATE`) -> `users` /
   `traders` (`FOR UPDATE`) -> `accounts` (`ORDER BY id ASC FOR UPDATE`).
4. **FSM & security:** order transitions are validated via `p2p_domain.state_machine`, QR uniqueness
   is enforced via `SHA-256` (`409 QR_DUPLICATE`), and secrets/tokens/passwords/2FA codes must never
   appear in logs (`p2p_observability.logging.sanitize_payload`).
5. **Layer separation:** zero-I/O business logic belongs in `_packages/domain`, I/O adapters in
   `_packages/*` or `_apps/api/services/`, HTTP transport in `_apps/api/api/`, and UI primitives in
   `_packages/ui`.

---

## 3. Agent Workflow

1. Read the local `AGENTS.md` for the target directory under `_apps/*` or `_packages/*`.
2. For end-to-end and automated scenarios, check
   [docs/AGENT_AUTOMATION.md](./docs/AGENT_AUTOMATION.md) (and
   [docs/FRONTEND_MVP_ROADMAP.md](./docs/FRONTEND_MVP_ROADMAP.md) when working on UI).
3. Whenever API routes or Pydantic schemas change, sync OpenAPI, the Python client, and Orval hooks
   via `make codegen` and verify zero drift with `--check`.
4. Whenever ORM models change, create an Alembic migration and verify a single `head`.
5. Before replying to the user, run checks for affected packages and format your changes.

---

## 4. Verification Commands & Commit Rules

Core commands are defined in [Makefile](./Makefile) and run in CI
([.github/workflows/ci.yml](./.github/workflows/ci.yml)):

```sh
make format     # pnpm exec oxfmt --write . && uv run --all-packages ruff format .
make lint       # pnpm exec oxlint . && uv run --all-packages ruff check .
make typecheck  # uv run --all-packages ty check
make test       # uv run --all-packages pytest
make codegen    # uv run --no-sync python -m p2p_api.codegen && pnpm --filter web codegen
```

Alembic migration consistency check (same as CI):

```sh
cd _apps/api && uv run --no-sync alembic heads && uv run --no-sync alembic branches
```

> [!NOTE]
> **Offline / isolated environments:** use `uv run --no-sync --all-packages ...` for `ruff`, `ty`,
> and `pytest`. For Node/TS packages when the external pnpm store is unavailable, run binaries
> directly (for example, `./_apps/web/node_modules/.bin/tsc -p _apps/web/tsconfig.json --noEmit`) or
> target specific directories (`pnpm exec oxfmt --check _apps/web`, `pnpm exec oxlint _apps/web`).
> `oxfmt` also formats `*.md` files (`printWidth = 100`, `proseWrap = "always"`).

**Commit rules ([commitlint.config.ts](./commitlint.config.ts)):**

- Conventional Commits: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`,
  `chore`, `revert`;
- Non-empty `type` and `subject`, maximum header length — `100` characters.

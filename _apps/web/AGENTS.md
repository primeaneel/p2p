# `_apps/web` — Frontend Client Agent Guide (Next.js 16 + FSD)

Guide for AI agents developing the P2P platform client web application (`Next.js 16`, `React 19`,
`TanStack Query v5`, `Orval`, `i18next`, `@p2p/ui`).

**Context & related guides:**

- Root rules: [../../AGENTS.md](../../AGENTS.md);
- Frontend MVP roadmap: [../../docs/FRONTEND_MVP_ROADMAP.md](../../docs/FRONTEND_MVP_ROADMAP.md);
- Agent development automation: [../../docs/AGENT_AUTOMATION.md](../../docs/AGENT_AUTOMATION.md);
- Component library `@p2p/ui`: [../../_packages/ui/AGENTS.md](../../_packages/ui/AGENTS.md);
- Backend API (`OpenAPI` contract source): [../api/AGENTS.md](../api/AGENTS.md).

---

## 1. Architecture & Directory Structure

`_apps/web` follows Feature-Sliced Design (FSD) on top of Next.js 16 App Router (Storybook is
removed):

- `app/` — Next.js 16 App Router routes (`layout.tsx`, `globals.css`, `[locale]/layout.tsx`,
  `[locale]/loading.tsx`, `[locale]/{auth,auth/telegram,user,trader,wallet,admin}/page.tsx`). Pages
  must remain thin wrappers rendering compositions from `src/views/`;
- `proxy.ts` — server-side Proxy (Next.js 16 replacement for `middleware.ts`) for detecting and
  redirecting URL locales (`/ru/*`, `/en/*`);
- `generated/` — auto-generated `Orval` TanStack Query v5 hooks (`generated/endpoints/`) and
  TypeScript models (`generated/model/`) from `../../_apps/api/generated/openapi.json` (config:
  `orval.config.ts`). **Do not edit manually!**
- `src/app/providers/` — global providers (`AuthProvider` / `useAuth`, `I18nProvider`,
  `QueryProvider`, `ThemeProvider` / `useTheme`), mounted in `app/[locale]/layout.tsx`;
- `src/views/`, `src/widgets/`, `src/features/`, `src/entities/` — FSD UI layers (views, `AppShell`,
  `AuthGuard`, `QrScanner`, `OrderStatusBadge`, etc.);
- `src/shared/` — shared infrastructure:
  - `api/mutator.ts` (`API_BASE_URL`, `AXIOS_INSTANCE`, `customInstance` — automatic
    `Authorization`, `X-Trader-Key`, `Idempotency-Key`, auto-refresh via `/v1/auth/refresh`);
  - `config/i18n/` (`settings.ts`, `client.ts`) and dictionaries
    `src/shared/config/locales/{ru,en}/`;
  - `hooks/use-auth-storage.ts`, `lib/qr.ts` (`generateQrMatrix`), `lib/timing.ts`
    (`useDebouncedValue`, `useThrottledCallback`), `lib/error.ts`;
- `src/test/setup.ts` and `e2e/critical-flows.spec.ts` — Vitest and Playwright configuration.

**Strict FSD import hierarchy (top-down only):** `app` -> `views` -> `widgets` -> `features` ->
`entities` -> `shared`. Importing from a higher layer into a lower layer is **forbidden**.
Cross-imports between slices of the same layer are allowed only through their public `index.ts`.

---

## 2. Critical Frontend Development Rules

### 2.1. UI Kit (`@p2p/ui` in `_packages/ui`) & React Hooks (`usehooks-ts`)

- Import all base primitives (`Button`, `Card`, `GlassPanel`, `Dialog`, `Tabs`, `Select`, `Switch`,
  `Table`, `DataTable`, `Input`, `Label`, `Badge`, `Alert`, `Skeleton`, `Separator`, `Tooltip`,
  `Avatar`, `Toaster`, etc.) from `@p2p/ui`;
- For browser state and standard hooks (`useLocalStorage` with `initializeWithValue: false`,
  `useEventListener`, `useCopyToClipboard`, `useDebounceValue`, `useMediaQuery`, etc.), use
  `usehooks-ts` (see [react-hooks](../../.agents/skills/react-hooks/SKILL.md)); extract provider
  storage/state logic into dedicated hooks under `src/shared/hooks/`;
- Avoid SSR hydration mismatches in React 19 / Next.js 16: do not read `localStorage` / `matchMedia`
  directly during render — use `usehooks-ts` (`initializeWithValue: false`) or
  `React.useSyncExternalStore`;
- Do not add Storybook dependencies or `*.stories.*` files.

### 2.2. API Client & Codegen (`Orval` + `TanStack Query v5`)

- Whenever routes or schemas change in `_apps/api`, run from the repository root:
  ```sh
  make codegen
  ```
  This regenerates `_apps/api/generated/openapi.json` and `_apps/web/generated/`.
- Perform API requests via generated `@generated/endpoints/*` hooks and `@generated/model/*` types;
- All monetary amounts (`RUB`, `USDT`) and rates (`rate_locked`) are passed and displayed as
  **strings** without float arithmetic (`StrictAmountRub` / `StrictDecimal` on the backend).

### 2.3. Localization (`i18next` + `[locale]` URL Segment)

- Supported locales: `ru` (default) and `en` (`src/shared/config/i18n/settings.ts`);
- Translations live in `src/shared/config/locales/{ru,en}/`;
- All application routes live under the `[locale]` segment.

---

## 3. Verification Commands for `_apps/web`

```sh
# Formatting and linting checks (from repo root)
pnpm exec oxfmt --check _apps/web
pnpm exec oxlint _apps/web

# TypeScript typecheck
./_apps/web/node_modules/.bin/tsc -p _apps/web/tsconfig.json --noEmit

# Unit tests (Vitest)
pnpm --filter web test

# Regenerate Orval hooks, production build, and E2E (Playwright)
pnpm --filter web codegen
pnpm --filter web build
pnpm --filter web test:e2e
```

<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your
training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's
directory; in monorepos the `next` package may not be visible from the repo root) before writing any
code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at
`node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates
the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

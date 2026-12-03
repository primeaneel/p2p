# `_apps/web` — Frontend Client Agent Guide (Next.js 16 + FSD)

Инструкция для AI-агентов по разработке клиентского веб-приложения P2P-платформы (`Next.js 16`,
`React 19`, `TanStack Query v5`, `Orval`, `i18next`, `@p2p/ui`).

**Контекст и смежные инструкции:**

- Корневые правила: [../../AGENTS.md](../../AGENTS.md);
- Дорожная карта Frontend MVP:
  [../../docs/FRONTEND_MVP_ROADMAP.md](../../docs/FRONTEND_MVP_ROADMAP.md);
- Автоматизация разработки агентом:
  [../../docs/AGENT_AUTOMATION.md](../../docs/AGENT_AUTOMATION.md);
- Библиотека компонентов `@p2p/ui`: [../../_packages/ui/AGENTS.md](../../_packages/ui/AGENTS.md);
- Backend API (`OpenAPI` источник контрактов): [../api/AGENTS.md](../api/AGENTS.md).

---

## 1. Текущее состояние и целевая архитектура

На текущем этапе в `_apps/web` оставлена инфраструктурная основа без UI-компонентов (страницы
`app/[locale]/*/page.tsx` заменены на минимальные заглушки `return null;`, Storybook удалён):

- `app/` — маршруты Next.js 16 App Router (`layout.tsx`, `globals.css`, `[locale]/layout.tsx`,
  `[locale]/loading.tsx`, `[locale]/{auth,user,trader,wallet,admin}/page.tsx`). Страницы должны
  оставаться тонкими обёртками, рендерящими композиции из `src/views/`;
- `proxy.ts` — серверный Proxy (Next.js 16 замена `middleware.ts`) для определения и редиректа
  URL-локали (`/ru/*`, `/en/*`);
- `generated/` — автогенерируемые `Orval` TanStack Query v5 хуки (`generated/endpoints/`) и
  TypeScript-модели (`generated/model/`) на основе `../../_apps/api/generated/openapi.json` (конфиг:
  `orval.config.ts`). **Не редактировать вручную!**
- `src/app/providers/` — глобальные провайдеры (`AuthProvider` / `useAuth`, `I18nProvider`,
  `QueryProvider`, `ThemeProvider` / `useTheme`), подключённые в `app/[locale]/layout.tsx`;
- `src/shared/` — инфраструктура:
  - `api/mutator.ts` (`API_BASE_URL`, `AXIOS_INSTANCE`, `customInstance` — автоматические
    `Authorization`, `X-Trader-Key`, `Idempotency-Key`, auto-refresh через `/v1/auth/refresh`);
  - `config/i18n/` (`settings.ts`, `client.ts`) и словари `src/shared/config/locales/{ru,en}/`;
  - `lib/qr.ts` (`generateQrMatrix`), `lib/timing.ts` (`useDebouncedValue`, `useThrottledCallback`);
- `src/test/setup.ts` и `e2e/critical-flows.spec.ts` — конфигурация Vitest и Playwright.

**Целевая иерархия FSD при добавлении UI (строго сверху вниз):** `app` -> `views` -> `widgets` ->
`features` -> `entities` -> `shared`. Импорт из вышестоящего слоя в нижестоящий **запрещён**.
Кросс-импорты между слайсами одного слоя разрешены только через публичный `index.ts`.

---

## 2. Критические правила разработки во фронтенде

### 2.1. UI-Kit (`@p2p/ui` в `_packages/ui`)

- Все базовые примитивы (`Button`, `Card`, `GlassPanel`, `Dialog`, `Tabs`, `Select`, `Switch`,
  `Table`, `DataTable`, `Input`, `Label`, `Badge`, `Alert`, `Skeleton`, `Separator`, `Tooltip`,
  `Avatar`, `Toaster` и др.) импортируй из `@p2p/ui`;
- Избегай ошибок SSR-гидратации в React 19 / Next.js 16: браузерные хранилища (`localStorage`,
  `matchMedia`) читай через `React.useSyncExternalStore` (как в
  `src/app/providers/auth-provider.tsx`), а не через `setState` в `useEffect`;
- Не добавляй Storybook-зависимости и файлы `*.stories.*`.

### 2.2. API-клиент и кодогенерация (`Orval` + `TanStack Query v5`)

- При изменении роутов или схем в `_apps/api` обязательно выполняй из корня:
  ```sh
  make codegen
  ```
  Это перегенерирует `_apps/api/generated/openapi.json` и `_apps/web/generated/`.
- Выполняй запросы к API через сгенерированные хуки `@generated/endpoints/*` и типы
  `@generated/model/*`;
- Все денежные суммы (`RUB`, `USDT`) и курсы (`rate_locked`) передаются и отображаются как
  **строки** без float-арифметики (`StrictAmountRub` / `StrictDecimal` на бэкенде).

### 2.3. Локализация (`i18next` + URL `[locale]`)

- Поддерживаемые локали: `ru` (по умолчанию) и `en` (`src/shared/config/i18n/settings.ts`);
- Переводы хранятся в `src/shared/config/locales/{ru,en}/`;
- Все маршруты приложения живут под сегментом `[locale]`.

---

## 3. Команды проверки `_apps/web`

```sh
# Проверка форматирования и линтинга (из корня репозитория)
pnpm exec oxfmt --check _apps/web
pnpm exec oxlint _apps/web

# Проверка типов TypeScript
./_apps/web/node_modules/.bin/tsc -p _apps/web/tsconfig.json --noEmit

# Unit-тесты (Vitest)
pnpm --filter web test

# Перегенерация Orval-хуков, production-сборка и E2E (Playwright)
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

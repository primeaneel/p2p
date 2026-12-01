# `_apps/web` — Frontend Client Agent Guide (FSD + Next.js 16)

Инструкция для AI-агентов по разработке клиентского веб-приложения P2P-платформы (`Next.js 16`,
`React 19`, `Feature-Sliced Design`, `TanStack Query v5`, `Orval`, `i18next`, `@p2p/ui`).

**Контекст и нормативные документы:**

- Корневые правила: [../../AGENTS.md](../../AGENTS.md);
- Дорожная карта (включая клиентский контур): [../../docs/ROADMAP.md](../../docs/ROADMAP.md);
- Контракты API: [../../docs/API_CONTRACTS.md](../../docs/API_CONTRACTS.md);
- Архитектура UI-кита: [../../_packages/ui/package.json](../../_packages/ui/package.json).

---

## 1. Архитектура Feature-Sliced Design (FSD)

Приложение организовано по методологии **FSD** в каталоге `src/`, а Next.js App Router (`app/`)
используется исключительно как тонкий слой маршрутизации:

- `app/` — маршруты Next.js 16 App Router (`layout.tsx`, `globals.css`, `[locale]/layout.tsx`,
  `[locale]/*/page.tsx`). Страницы внутри `app/[locale]/` только рендерят соответствующий `View` из
  `@/views`;
- `proxy.ts` — серверный Proxy (Next.js 16 замена `middleware.ts`) для определения и редиректа
  URL-локали (`/ru/*`, `/en/*`);
- `generated/` — автогенерируемые `Orval` TanStack Query v5 хуки (`generated/endpoints/`) и
  TypeScript-модели (`generated/model/`) на основе `../../_apps/api/generated/openapi.json` (из
  `_apps/api/src/p2p_api/api/openapi.py`). **Не редактировать вручную!**
- `src/app/` — инициализация приложения и глобальные провайдеры (`providers/auth-provider.tsx`,
  `providers/i18n-provider.tsx`, `providers/query-provider.tsx`);
- `src/views/` — композиция страниц (`home`, `auth`, `user`, `wallet`, `trader`, `admin`);
- `src/widgets/` — самостоятельные композитные блоки интерфейса (`app-shell`);
- `src/features/` — пользовательские сценарии и действия (`language-switcher`, формы и т.д.);
- `src/entities/` — бизнес-сущности и их презентационные компоненты (`order/ui/order-card.tsx`);
- `src/shared/` — переиспользуемая инфраструктура без бизнес-привязки (`api/mutator.ts`,
  `config/i18n/`, `config/locales/{ru,en}/common.json`).

**Правило иерархии импортов FSD (строго сверху вниз):** `app` -> `views` -> `widgets` -> `features`
-> `entities` -> `shared`. Импорт из вышестоящего слоя в нижестоящий **запрещён**. Кросс-импорты
между слайсами одного слоя разрешены только через публичное API (`index.ts`).

---

## 2. Критические правила разработки во фронтенде

### 2.1. UI-Kit (`@p2p/ui` в `_packages/ui`)

- Все базовые примитивы интерфейса (`Button`, `Card`, `GlassPanel`, `Dialog`, `Tabs`, `Select`,
  `Switch`, `Table`, `Input`, `Label`, `Badge`, `Alert`, `Skeleton`, `Separator`, `Tooltip`,
  `Avatar`) импортируются из `@p2p/ui`;
- Визуальный язык — **Liquid Glass** (`glass-surface`, `liquid-backdrop`, `liquid-glass-react`
  внутри `GlassPanel`);
- Все новые UI-компоненты в `_packages/ui` должны следовать паттернам `shadcn/ui` (`cn()`, `cva`,
  `Radix UI`) и поддерживать SSR без ошибок гидратации (используй `useSyncExternalStore` вместо
  `setState` в `useEffect`).

### 2.2. API-клиент и кодогенерация (`Orval` + `TanStack Query v5`)

- При изменении роутов или схем в `_apps/api` обязательно выполняй из корня:
  ```sh
  make codegen
  ```
  Это синхронизирует `_apps/api/generated/openapi.json` и перегенерирует `_apps/web/generated/`.
- Запросы к API выполняются через сгенерированные хуки `@generated/endpoints/*` и кастомный
  Axios-мутатор `src/shared/api/mutator.ts`, который автоматически подставляет `Authorization`,
  `X-Trader-Key` и `Idempotency-Key` (для `POST` / `PUT` / `PATCH`).
- Все денежные суммы (`RUB`, `USDT`) и курсы передаются и отображаются как **строки** без арифметики
  с `number`/`float`.

### 2.3. Локализация (`i18next` + URL `[locale]`)

- Поддерживаемые локали: `ru` (по умолчанию) и `en` (`src/shared/config/i18n/settings.ts`);
- Переводы хранятся в `src/shared/config/locales/{ru,en}/common.json`;
- Переключение языка происходит через URL (`/ru/...` <-> `/en/...`) компонентом `LanguageSwitcher`.

---

## 3. Команды проверки `_apps/web` и `_packages/ui`

```sh
# Форматирование и линтинг (из корня репозитория)
pnpm exec oxfmt --write .
pnpm exec oxlint .

# Проверка типов
pnpm --filter @p2p/ui typecheck
pnpm --filter web exec tsc --noEmit

# Перегенерация Orval-хуков и production-сборка Next.js
pnpm --filter web codegen
pnpm --filter web build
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

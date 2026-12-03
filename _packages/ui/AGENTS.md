# `_packages/ui` — Liquid Glass Design System Agent Guide (`@p2p/ui`)

Инструкция для AI-агентов по разработке переиспользуемой библиотеки UI-компонентов
(`package = "@p2p/ui"`, `React >= 19`, `Tailwind CSS v4`, `Radix UI`, `cva`, `Lucide`).

**Контекст:**

- Корневые правила: [../../AGENTS.md](../../AGENTS.md);
- Клиентское приложение: [../../_apps/web/AGENTS.md](../../_apps/web/AGENTS.md);
- Дорожная карта Frontend MVP:
  [../../docs/FRONTEND_MVP_ROADMAP.md](../../docs/FRONTEND_MVP_ROADMAP.md);
- Конфигурация shadcn/ui: [./components.json](./components.json).

---

## 1. Структура пакета (`src/`)

- `src/index.ts` — единственный публичный entrypoint (`exports["."]`). Все компоненты, хуки и
  утилиты для `_apps/web` экспортируются отсюда;
- `src/styles/glass.css` — единая таблица стилей (`exports["./styles.css"]`), Tailwind v4 токены,
  анимации (`tw-animate-css`), шрифты `@fontsource-variable/*` и тема **Liquid Glass**;
- `src/components/glass/` — UI-примитивы и составные компоненты (`Button`, `Card`, `Dialog`, `Tabs`,
  `Select`, `Switch`, `Table`, `DataTable`, `Input`, `Label`, `Badge`, `Alert`, `Skeleton`,
  `Separator`, `Tooltip`, `Avatar`, `GlassPanel`, `GlassEffects`, `Toaster` и др.);
- `src/hooks/` — `use-glass-pointer.ts`, `use-sliding-indicator.ts`;
- `src/lib/` — `glass-cn.ts` (`cn()`), `glass-variants.ts` (`glassVariants`), `glass-portal.tsx`,
  `glass-theme.ts`, `glass-optics.ts`, `glass-charts.ts`, `glass-toolbar-layout.ts`,
  `glass-transitions.ts`.

---

## 2. Критические правила для `@p2p/ui`

1. **Никакой бизнес-логики и API-запросов:** `_packages/ui` — чистый UI-кит. Запрещены импорты из
   `_apps/web`, упоминания доменных API-эндпоинтов, Orval-хуков и i18n-словарей.
2. **SSR / React 19 безопасность:**
   - Не читай `window`, `document` или `localStorage` напрямую в теле рендера;
   - Для подписки на внешнее браузерное состояние используй `React.useSyncExternalStore` (а не
     `setState` внутри `useEffect`), чтобы не ловить hydration mismatch в Next.js 16.
3. **Паттерны компонентов:**
   - Новые компоненты размещай в `src/components/glass/`, стилизуй через `cn()` + `cva`, опирайся на
     `Radix UI` / `lucide-react` и CSS-переменные из `src/styles/glass.css`;
   - Обязательно добавляй реэкспорт в `src/index.ts` и следи за `data-slot` атрибутами;
   - Соблюдай правила доступности `jsx-a11y` (семантические теги, `aria-*`, фокус).
4. **Без Storybook:** Storybook удалён из пакета; не создавай файлы `*.stories.tsx` и конфигурации
   `.storybook/`.

---

## 3. Команды проверки `_packages/ui`

```sh
# Проверка типов TypeScript пакета (из корня или _packages/ui)
pnpm --filter @p2p/ui run typecheck
# Либо напрямую при работе в изолированном окружении:
./_packages/ui/node_modules/.bin/tsc -p _packages/ui/tsconfig.json --noEmit

# Линтинг и форматирование (при правке _packages/ui обязательно проверяй изменённые файлы)
pnpm exec oxlint _packages/ui
pnpm exec oxfmt --check _packages/ui
```

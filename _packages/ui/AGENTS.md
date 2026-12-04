# `_packages/ui` — Liquid Glass Design System Agent Guide (`@p2p/ui`)

Guide for AI agents developing the reusable UI component library (`package = "@p2p/ui"`,
`React >= 19`, `Tailwind CSS v4`, `Radix UI`, `cva`, `Lucide`).

**Context:**

- Root rules: [../../AGENTS.md](../../AGENTS.md);
- Client application: [../../_apps/web/AGENTS.md](../../_apps/web/AGENTS.md);
- Frontend MVP roadmap: [../../docs/FRONTEND_MVP_ROADMAP.md](../../docs/FRONTEND_MVP_ROADMAP.md);
- shadcn/ui config: [./components.json](./components.json).

---

## 1. Package Structure (`src/`)

- `src/index.ts` — single public entrypoint (`exports["."]`). All components, hooks, and utilities
  for `_apps/web` are exported from here;
- `src/styles/glass.css` — unified stylesheet (`exports["./styles.css"]`), Tailwind v4 tokens,
  animations (`tw-animate-css`), `@fontsource-variable/*` fonts, and the **Liquid Glass** theme;
- `src/components/glass/` — UI primitives and composite components (`Button`, `Card`, `Dialog`,
  `Tabs`, `Select`, `Switch`, `Table`, `DataTable`, `Input`, `Label`, `Badge`, `Alert`, `Skeleton`,
  `Separator`, `Tooltip`, `Avatar`, `GlassPanel`, `GlassEffects`, `Toaster`, etc.);
- `src/hooks/` — `use-glass-pointer.ts`, `use-sliding-indicator.ts`;
- `src/lib/` — `glass-cn.ts` (`cn()`), `glass-variants.ts` (`glassVariants`), `glass-portal.tsx`,
  `glass-theme.ts`, `glass-optics.ts`, `glass-charts.ts`, `glass-toolbar-layout.ts`,
  `glass-transitions.ts`.

---

## 2. Critical Rules for `@p2p/ui`

1. **No business logic or API calls:** `_packages/ui` is a pure UI kit. Imports from `_apps/web`,
   references to domain API endpoints, Orval hooks, and i18n dictionaries are forbidden.
2. **SSR / React 19 safety:**
   - Do not read `window`, `document`, or `localStorage` directly during render;
   - Use `React.useSyncExternalStore` (rather than `setState` inside `useEffect`) to subscribe to
     external browser state so Next.js 16 does not hit hydration mismatches.
3. **Component patterns:**
   - Place new components in `src/components/glass/`, style with `cn()` + `cva`, and build on
     `Radix UI` / `lucide-react` and CSS variables from `src/styles/glass.css`;
   - Always re-export new components from `src/index.ts` and preserve `data-slot` attributes;
   - Follow `jsx-a11y` accessibility rules (semantic HTML, `aria-*` attributes, focus management).
4. **No Storybook:** Storybook has been removed from the package; do not create `*.stories.tsx`
   files or `.storybook/` configs.

---

## 3. Verification Commands for `_packages/ui`

```sh
# TypeScript typecheck for the package (from repo root or _packages/ui)
pnpm --filter @p2p/ui run typecheck
# Or directly in an isolated environment:
./_packages/ui/node_modules/.bin/tsc -p _packages/ui/tsconfig.json --noEmit

# Linting and formatting (always check modified files when editing _packages/ui)
pnpm exec oxlint _packages/ui
pnpm exec oxfmt --check _packages/ui
```

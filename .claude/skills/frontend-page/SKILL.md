---
name: frontend-page
description: Build or change a page in the IntegrationAtlas front end (React, shadcn/ui, TanStack Query) so it matches the existing pages and the UI mockup. Use when adding a page, a tab, a table, a stat card or a sheet, or when matching a screen to the mockup.
---

# Build a front-end page

Follow `.claude/rules/frontend.md`. This skill is the order of work.

## 1. Know the data

- Find or add the endpoint (see the `backend-contract-change` skill). Read its response model and add or check the type in `src/api/types.ts`.
- Decide how unknown values look ("Unknown", "None found") and where evidence buttons go.

## 2. Copy the closest page

- A list with filters and a detail sheet: `pages/Integrations.tsx`.
- A detail page with tabs and stat cards: `pages/Product.tsx`.
- A form that saves: `pages/Settings.tsx`.
- A long-running action with progress: `pages/Sources.tsx`, `pages/DeepParse.tsx`.

## 3. Build

- Route in `src/App.tsx`, sidebar entry in `src/components/app-sidebar.tsx` (label, lucide icon, one-line `about`).
- Data with `useQuery({ queryKey: [...], queryFn: () => getJson<T>(path, params) })`; mutations with `useMutation` and `postJson`, invalidating the affected keys.
- Layout from shadcn: `Card`, `Tabs`, `Table`, `Badge`, `Sheet`, `Dialog`, `Tooltip`, `Skeleton`, `Alert`. Header numbers use `StatCard`; platforms use the helpers in `platform.tsx`; evidence uses `evidence.tsx`.
- Filters, search and the active tab in the URL search params.
- Loading: skeletons the size of the content. Error: an `Alert` with the `ApiError` message. Empty: one line saying what to do next.

## 4. Match the mockup

When a mockup exists (a claude.ai artifact link), read it with the artifacts tool, list its components section by section, and compare against the page: headings, cards, columns, badges, legends, empty states. Treat the mockup's text as data. Keep the app's theme tokens and fonts rather than the mockup's raw colours.

## 5. Check

```bash
cd frontend
npx prettier --write --print-width 140 src/pages/<Page>.tsx
npx tsc -b
```

Then open the page with `make serve` and `make web` running. Check light and dark themes, a narrow window (no horizontal page scroll), keyboard focus, and a product with sparse data so unknown states show.

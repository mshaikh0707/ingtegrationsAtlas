---
paths:
  - "frontend/**"
---

# Frontend rules

React 19, Vite, TypeScript, Tailwind v4, shadcn/ui, TanStack Query, react-router 7, lucide-react.

## Structure

- Pages live in `src/pages/<Name>.tsx`, are routed in `src/App.tsx`, and are listed in the sidebar in `src/components/app-sidebar.tsx` with a label, an icon and a one-line `about` (shown in the header).
- shadcn primitives are in `src/components/ui/`. Add new ones with the shadcn CLI rather than writing them by hand, and don't edit them for one page's needs; wrap them instead.
- Shared pieces: `stat-card.tsx` (`StatGrid` around `StatCard`s), `map/` (the ecosystem and architecture views), `platform.tsx` (platform badges and dots), `evidence.tsx` (the evidence panel), `AnswerMarkdown.tsx`, `chat-store.tsx` (chat state kept across tabs).
- Import with the `@/` alias.

## Data

- Call the API only through `src/api/client.ts` (`getJson`, `postJson`) inside TanStack Query hooks. Query keys start with the resource name: `["product", name]`.
- Types for every response are in `src/api/types.ts` and match the backend's Pydantic models field for field. Change both in the same change.
- Show loading with `Skeleton`, and errors with the `ApiError` message, which already says how to fix the problem.
- Unknown values are shown as "Unknown" or "None found", never hidden as if they were absent and never filled with a guess.
- Every fact shown has its evidence button where an `evidence_id` exists; it opens the evidence panel.
- Keep filters and the selected tab in the URL (`?q=&platform=&tab=`) so a view can be shared.

## Look

- Use the theme tokens (`bg-background`, `text-muted-foreground`, `bg-success`, `bg-warning`, `bg-destructive`, `chart-1..5`), never raw hex values; both light and dark themes must work.
- Colour means platform (`platformColour`, `--platform-*`), and nothing else but status and purple for actions; categories use `CATEGORY_ICON`. No gradients.
- Fonts come from the theme (Archivo, Geist Mono). Sentence case for labels and headings; no all-caps eyebrows.
- No horizontal page scroll: wide tables sit in their own scroll container.
- Visible keyboard focus, `aria-label` on icon-only buttons, and `role="status"` for live status.
- Copy is plain and specific: buttons say what happens ("Start ingest"), empty states say what to do next, errors say what went wrong and how to fix it.

## Checks

- `npx tsc -b` in `frontend/` must pass.
- Format with `npx prettier --write --print-width 140 <files>`.
- Check a UI change in the browser against the running API (`make serve`, `make web`), in both themes.

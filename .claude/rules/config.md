---
paths:
  - "config/**"
---

# Config rules

`config/` is where platform, product and vendor names belong; the backend reads them from here.

- Validate after every change: `uv run atlas config check`. The loader validates every file against its Pydantic model, regexes included.
- `sources/<id>.yaml` is one source profile. Test a profile change with `uv run atlas profile test <id>` before an ingest.
- `products.yaml`: `focus` products have a canonical `name`, a `vendor` and lower-case `aliases`. Add an alias when a product was renamed or is spelled differently on a platform; don't create a second product.
- `taxonomy.yaml`: use-case `types` (each with its category and keywords), canonical response `actions` with their phrasings, and the `vocab` for auth, pagination, rate limits and schemas. A new value here is a contract change: update `plan.md` §4.4.
- `views.yaml` describes every column of every `v_*` view for the agent; keep it in step with the migrations.
- `glossary.yaml` holds the terms the chat defines without a model call. Definitions are short, neutral and true for every platform.
- `licensing_sources.yaml` holds 1 to 5 public vendor URLs per product: API permission, edition or pricing, and trial pages.
- `models.yaml` and `providers.yaml` are also written by the Settings page. Keep them hand-editable, and never put a secret in them: keys live in `.env`.
- Contract changes to any config model are recorded in `plan.md` in the same change.

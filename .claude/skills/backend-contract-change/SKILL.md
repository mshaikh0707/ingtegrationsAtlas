---
name: backend-contract-change
description: Checklist for changing a contract in IntegrationAtlas, meaning a fact table, view, record model, agent tool, API endpoint or config model, so that migrations, views, the agent, the front end, tests and plan.md stay in step. Use before adding or changing any table, column, view, tool or endpoint.
---

# Change a backend contract

`plan.md` §4 to §7 are the contracts. A change lands in one change set with everything below that applies.

## New or changed fact table

1. Migration `migrations/versions/00NN_<what>.py` with the next number. Include `downgrade`. Every row has `evidence_id` referencing `evidence`.
2. View `v_<name>` in the same migration, joining names the agent needs (platform, integration, product) so the agent never joins raw tables.
3. `config/views.yaml`: a description for the view and for every column. The agent reads these.
4. `backend/atlas/store/views.sql`: `GRANT SELECT` to the agent role if the agent may read it.
5. If the rows belong to one integration, add the table to `writer.FACT_TABLES`, and make sure `writer._clear` removes rows in other tables that cite this integration's evidence before the evidence is deleted.
6. A record model in `ingest/records.py` and the writer insert.
7. `uv run atlas db upgrade` on the dev database, then a test that writes and reads the rows in `atlas_test`.

## New or changed agent tool

1. Arguments model in `agent/args.py` (Pydantic, with field descriptions; they become the tool schema).
2. Function in `agent/tools.py` returning a `ToolResult` whose rows carry evidence ids; register it in the `TOOLS` table, which `run_tool` dispatches from.
3. Read only `v_*` views through the agent engine.
4. Tests in `tests/agent/test_tools.py` against the seed data, including an unknown or empty case.
5. If the system prompt should mention it, edit `agent/prompts.py`.

## New or changed endpoint

1. Route in the matching `api/routes_*.py` (or a new router registered in `api/app.py`), with a response model.
2. Errors with actionable `detail` and the right status (404, 409, 422, 503).
3. Matching types in `frontend/src/api/types.ts`.
4. Tests in `tests/api/test_api.py` for success and each error status.

## New or changed config model

1. Model in `backend/atlas/config/models.py`, loaded and validated in `config/loader.py` (regexes compiled at load time).
2. `uv run atlas config check` passes on the real config.
3. A loader test in `tests/test_config.py`.

## Always

- Update `plan.md`: the contract section, the task's status line, and the amendment note near the top listing the sections touched.
- No platform or product names in `backend/`.
- `make check` green, and `npx tsc -b` in `frontend/` if types changed.
- Restart the API after backend changes.

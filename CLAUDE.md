# CLAUDE.md

Guidance for Claude Code sessions in this repository. The coding rules are in AGENTS.md and are imported here; the contracts (models, tables, views, tools, endpoints) and the task list are in `plan.md`.

@AGENTS.md

## What this is

IntegrationAtlas answers questions about public security and observability integrations, with a citation for every claim. Ingestion reads integration sources (git repos, archives, doc pages) into Postgres; derive computes priorities; a read-only agent answers questions through tools over views; a React front end shows a map of the ecosystem, chat, coverage, integrations, sources, products, runs, build briefs and settings.

## Commands

| Task | Command |
|---|---|
| Install | `make setup` (uv sync + npm ci) |
| Start the database | `make up` (Postgres 16 + pgvector on port 5433) |
| Migrate | `make migrate` |
| Check config | `uv run atlas config check` |
| Load data | `uv run atlas ingest` (`--offline` re-reads saved files, `--reextract` forces extraction, `--limit N` per source, `--unit SOURCE:KEY [--deep]` for named integrations, `--selected` for the Deep parse choice) |
| Derive priorities and licensing | `uv run atlas derive` |
| Ask from the CLI | `uv run atlas ask "..."` |
| Evaluate | `uv run atlas eval` (`--extraction` and `--cost` take seconds; `--answers` asks all 50 questions again); writes `eval/report.md` |
| API | `make serve`, or `uv run atlas serve --port 8010`; docs at `/docs` |
| Front end | `make web` (Vite on 5173; API base from `VITE_API_URL`, default `http://localhost:8010`) |
| Lint, format, tests | `make check` (ruff check, ruff format --check, `pytest -m "not network and not llm"`); about 10 minutes |
| One test file | `uv run pytest tests/agent/test_guard.py -q` |
| Front end types | `npx tsc -b` in `frontend/` |

A task is done only when `make check` is green. Run one pytest session at a time, or set `ATLAS_TEST_DB=atlas_test_<name>` for each and start them 25 s apart: by default tests share the `atlas_test` database (separate from the dev database, so tests can run during an ingest).

## Layout

- `backend/atlas/ingest/`: fetch, discover, readers, rules, heuristics, trim, LLM extract, normalise, chronology, licensing, `licence_rules` (connector-doc licence sentences), `writer`, `pipeline`.
- `backend/atlas/derive/`: priority scores and tiers.
- `backend/atlas/agent/`: `guard` (subject guard and glossary answers), `loop`, `tools`, `citations`, `sessions`, `brief`, `prompts`.
- `backend/atlas/api/`: FastAPI app, one `routes_*.py` per area.
- `backend/atlas/eval/`: scores extraction, product grouping, evidence and answers against the labels in `eval/`.
- `backend/atlas/llm/`: the only way to call a model (gateway, cost, cache, embeddings, session outbox).
- `backend/atlas/store/views.sql`: the `v_*` views and the read-only `atlas_agent` role.
- `migrations/versions/`: Alembic migrations, numbered `00NN_*.py`.
- `config/`: sources (`sources/*.yaml`, one per platform), products, taxonomy, priority, models, providers, licensing sources, views, glossary.
- `frontend/src/`: React 19, Vite, Tailwind v4, shadcn, TanStack Query, react-router; pages in `pages/`, API types in `api/types.ts`.
- `tests/`: mirrors `backend/atlas`; fixtures in `tests/fixtures/` (no network).

## Working rules beyond AGENTS.md

- **Names stay in config.** `tests/test_no_platform_names.py` scans `backend/`, docstrings and comments included. Write "the platform" or "the product", and put names in `config/`.
- **Contract changes update `plan.md` in the same change**, and the amendment note near its top lists the sections touched.
- **Schema changes** are a new Alembic migration; a new fact table also needs a `v_*` view, a `config/views.yaml` entry, and grants in `views.sql` if the agent reads it.
- **Fact tables cite evidence.** When an integration is re-read, `writer._clear` deletes its facts and then its evidence, so any row elsewhere that cites that evidence must be cleared first or the delete fails on a foreign key.
- **LLM roles** are set in `.env` (`ATLAS_EXTRACT_ROLE`, `ATLAS_AGENT_ROLE`, `ATLAS_LICENCE_ROLE`) and mapped to models in `config/models.yaml`. A role on the session outbox writes requests to `data/llm_outbox/<id>.request.json`; answer them with `<id>.answer.json`, then run `uv run atlas extract answers`. `atlas extract pending` lists them.
- **Unknown is an answer.** Never fill a value the source does not state.
- **The chat guard** (`agent/guard.py`) answers glossary terms from `config/glossary.yaml` and turns down off-topic questions before any model call; new terms go in the glossary, not the code.
- **Front end:** use shadcn components and lucide icons; keep API types in `frontend/src/api/types.ts` in step with the Pydantic response models.
- **Network:** don't start a full network ingest unless asked; `atlas ingest --offline` is safe.
- **Restart the API** after backend changes; it does not reload itself.

## Rules and skills

Path-scoped rules load when matching files are touched:

- `.claude/rules/backend.md`: `backend/`, `migrations/`, `tests/`.
- `.claude/rules/frontend.md`: `frontend/`.
- `.claude/rules/config.md`: `config/`.

Project skills in `.claude/skills/`:

- `integration-expertise`: SIEM, SOAR and observability; how each platform packages integrations; schemas, actions, API patterns, licensing terms.
- `add-source-profile`: add or fix a platform profile in `config/sources/`.
- `backend-contract-change`: the checklist for a table, view, tool, endpoint or config model.
- `frontend-page`: build or change a page and match it to the mockup.
- `answer-llm-outbox`: answer saved model requests in this session.

## Never commit

`.env`, anything in `data/`, `.vscode/`, `frontend/tsconfig.tsbuildinfo`.

## Environment notes

- Postgres runs in the `integrationatlas-db-1` container on port 5433 (database and user `atlas`); the API uses port 8010. These avoid clashing with other local servers on 5432 and 8000.
- On Windows, set `PYTHONIOENCODING=utf-8` when running the CLI from Git Bash.

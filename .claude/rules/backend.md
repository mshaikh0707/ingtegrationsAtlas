---
paths:
  - "backend/**"
  - "migrations/**"
  - "tests/**"
---

# Backend rules

These apply on top of AGENTS.md whenever Python, migrations or tests change.

## Code

- Python 3.12 with type hints on every function. Pydantic v2 models for anything that crosses a boundary (config, records, API, tool arguments).
- Database access is SQLAlchemy 2 Core with `text()` and bound parameters (`:name`). Never build SQL with f-strings from input.
- Use `logging.getLogger(__name__)`; no `print` outside `cli.py`.
- Module docstrings say what the module is for, in one or two sentences.
- No platform or product names anywhere in `backend/`, comments and docstrings included. Say "the platform", "the product", "the vendor", and read names from `config/`.
- Every model call goes through `atlas.llm` (gateway, cost, cache, outbox). Never import a provider SDK.
- `atlas.ingest` never imports `atlas.agent`. The agent reads through the `atlas_agent` role, which only selects from `v_*` views and evidence.

## Data

- Every stored fact has an `evidence_id`, and an LLM value is kept only when its quote is found in the cited file.
- Unknown is an answer: store `unknown`, `none_found` or `NULL`, never a guess.
- A new fact table needs, in the same change: an Alembic migration (`migrations/versions/00NN_*.py`, next number), a `v_*` view, a `config/views.yaml` entry for every column, a grant in `store/views.sql` if the agent reads it, an entry in `writer.FACT_TABLES` if it is per integration, and the contract in `plan.md`.
- `writer._clear` deletes an integration's facts and then its evidence. A row in another table that cites that evidence must be removed first, or the re-read fails on a foreign key.

## API

- One router per area in `api/routes_*.py`, registered in `api/app.py`. Response models live in `api/schemas.py` or next to the route.
- Errors are `HTTPException` with a `detail` a person can act on (what was wrong, how to fix it). Status codes: 404 missing, 409 busy or conflicting, 422 invalid, 503 the database or model is unreachable.
- When a response model changes, change `frontend/src/api/types.ts` in the same change.

## Tests

- Tests mirror the package (`tests/ingest/`, `tests/agent/`, ...). They use the `atlas_test` database, created and migrated by `tests/conftest.py`, and seed data from `tests/fixtures/seed.sql`.
- No network: use files in `tests/fixtures/`. Mark real network tests `@pytest.mark.network` and real model tests `@pytest.mark.llm`; both are skipped by `make check`.
- Mock the model through `atlas.llm`, not by patching a provider.
- Run one pytest session at a time, or give each its own database (`ATLAS_TEST_DB=atlas_test_<name>`) and start them 25 s apart; sessions sharing one drop it under each other.
- Done means `make check` is green: `ruff check`, `ruff format --check` and pytest.

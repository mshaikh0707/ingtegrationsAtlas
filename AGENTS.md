# Rules for every coding session

Copied from `plan.md` section 1. Section references (§) point to `plan.md`.

1. **No platform or product names in `backend/`.** Platforms live in `config/sources/*.yaml`; products in `config/products.yaml`. Test `tests/test_no_platform_names.py` enforces this.
2. **Evidence or it does not exist.** Every stored fact has an `evidence_id`. Every agent claim cites one. Never store an LLM value whose quote is not in the cited file.
3. **Contracts are in this file (§4–§7).** Do not change a model, table, view, tool or endpoint without updating this file in the same change.
4. **One task at a time** (§9). A task is done when its "Done when" tests pass and `make check` (ruff + pytest) is green.
5. **No network in unit tests.** Use `tests/fixtures/`. Network tests are marked `@pytest.mark.network` and skipped by default.
6. **Every LLM call goes through `atlas.llm`.** No direct provider SDK imports elsewhere.
7. **Ingestion never imports from `atlas.agent`, and the agent never writes to fact tables.** The agent connects with the read-only `ATLAS_AGENT_DATABASE_URL`.
8. **Unknown is a valid value.** Use `unknown` / `none_found` / `null`. Never guess.
9. Write Python 3.12 with type hints, Pydantic v2 models, SQLAlchemy 2 Core or ORM, and `logging` (no prints in library code).

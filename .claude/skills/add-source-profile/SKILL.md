---
name: add-source-profile
description: Add or change a source profile in config/sources/*.yaml so IntegrationAtlas can read a new platform or a new kind of file. Use when a platform, repo, archive folder or doc site is added, or when a profile misses names, use cases, endpoints, mappings, versions or licence sentences.
---

# Add or change a source profile

A profile tells the generic ingest code where a platform's integrations are and which files say what. The backend has no platform knowledge; everything platform-specific goes in the profile. Read the `integration-expertise` skill for how platforms package integrations.

## 1. Look at real files first

Clone or open two or three real integrations of different shapes (one small, one large, one old). Note where the name, version, description, use cases, API calls, field mappings and changelog live. Save a trimmed copy of each under `tests/fixtures/<source_id>/` for tests; no network in unit tests.

## 2. Write `config/sources/<id>.yaml`

Copy the closest existing profile (`sentinel.yaml` for nested JSON, `elastic.yaml` for YAML packages, `splunk_soar.yaml` for one repo per integration, `splunk_addons.yaml` for archives) and change:

- `id`, `platform`, `default_categories`, and `category_map` if the manifest has its own categories.
- `fetch`: `git` (one repo, `sparse_paths`), `git_org` (many repos), `archive_dir` (files under `data/`), or `http_docs`.
- `unit`: the glob for one integration, `require` files that must exist, `exclude` and `skip_if` for templates.
- `roles`: file globs per role (`manifest`, `connector`, `playbook`, `mapping`, `changelog`, `docs`, `code`, `metrics`). Folder names often vary in case; list each spelling.
- `rules`: JMESPath per field (`name`, `version`, `description`, `publisher`, `categories`, `use_cases`, `endpoints`, `field_mappings`), most specific rule first. Use `many: true` for lists, `kql: true` or the profile's mapping format for mappings, and `target_schema` for the schema mapped into.
- `changelog`: its format and date format.
- `field_noise` and `licence_noise`: regexes for suffixes and sentences that look like matches but are not (cloud hosting costs, open-source licences).
- `llm.hint`: one or two sentences on how this platform packages an integration, for the extractor prompt.

Rules beat the LLM: anything a rule can read is free, exact and has evidence by construction.

## 3. Test it

```bash
uv run atlas config check
uv run atlas profile test <id> --sample 5
uv run atlas profile test <id> --unit "<one unit key>"
```

`profile test` prints what each rule extracted, with evidence, and stores nothing. Check names, use-case types, endpoints and mappings by hand against the files. Fix rules until the sample is right, then write a test in `tests/ingest/` against the fixtures.

## 4. Load it

Ask before a network ingest. Then `uv run atlas ingest` (or `--offline` to re-read saved files), `uv run atlas derive`, and look at the Sources and Integrations pages.

## 5. Record it

Update `plan.md` (the profile contract in §4.1 if a new key was needed, the source list) and, if the profile needed a new config key, the Pydantic model in `backend/atlas/config/models.py` with a loader test. `tests/test_no_platform_names.py` must still pass: the new platform's name may appear only in `config/`.

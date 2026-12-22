# IntegrationAtlas

IntegrationAtlas reads public security and observability integrations, such as Sentinel solutions, Elastic packages, Splunk add-ons and SOAR apps, and Datadog checks. It stores what each one does, with evidence for every fact. Then it answers questions about them with citations, in a web app, an HTTP API and a CLI.

- **Ask**: cited answers about products, platforms, use cases, APIs, field mappings, error handling, licences, release order and priorities. Off-topic questions get a fixed reply, and terms such as SIEM or SOAR are defined from `config/glossary.yaml`.
- **Coverage**: products by platform, gaps, and a page per product with Licensing, Timeline and Priority tabs.
- **Build brief**: what other platforms already implement for a product, as a starting point for a new integration.
- **Sources, Deep parse, Runs, Settings**: source profiles and ingest, choosing integrations to read in depth, traces with token cost, and the LLM per role.

`plan.md` is the contract: models, tables, views, tools and endpoints. `AGENTS.md` has the rules every change follows.

## Requirements

| Tool | Version | Used for |
|---|---|---|
| [Git](https://git-scm.com/) | any recent | fetching the integration repositories |
| [uv](https://docs.astral.sh/uv/) | 0.5 or later | Python 3.12 and the backend's packages |
| [Node.js](https://nodejs.org/) | 20 or later, with npm | the web app |
| [Docker](https://docs.docker.com/get-docker/) | with Compose v2 | Postgres 16 with pgvector |
| make | optional | the shortcuts below; each one's commands are given too |

You also need at least one LLM:

- **Hosted**: an Anthropic API key, or Claude through Bedrock, Vertex AI or Foundry (set these up on the Settings page).
- **Local**: [Ollama](https://ollama.com/), with `ollama pull qwen2.5:3b`. It is free, but slower and less accurate.

The machine needs about 8 GB of RAM and 10 GB of disk for the repositories and the database.

On Windows, run the commands in Git Bash. In PowerShell, set environment variables with `$env:NAME = "value"`.

## Install from scratch

```bash
# 1. Get the code
git clone <this repository> integrationAtlas
cd integrationAtlas

# 2. Settings: copy the example, then fill in a key (see "Configure" below)
cp .env.example .env

# 3. Python and web packages
make setup                      # = uv sync && npm ci --prefix frontend

# 4. Start the database (Postgres on localhost:5433)
make up                         # = docker compose up -d --wait db

# 5. Create the tables, views and the read-only agent role
make migrate                    # = uv run alembic upgrade head

# 6. Check that the config files are valid and the models answer
uv run atlas config check
uv run atlas llm smoke
```

## Configure

Edit `.env`:

| Variable | What to set |
|---|---|
| `DATABASE_URL` | Keep the default: `postgresql+psycopg://atlas:atlas@localhost:5433/atlas`. |
| `ATLAS_AGENT_DATABASE_URL` | Keep the default: the chat reads through the read-only `atlas_agent` role, which the migrations create. |
| `ANTHROPIC_API_KEY` | Your key, for the hosted roles in `config/models.yaml`. Leave it empty if you only use Ollama. |
| `OLLAMA_API_BASE` | `http://localhost:11434` when you use Ollama. |
| `GITHUB_TOKEN` | Optional. A token with no scopes raises GitHub's rate limit when the SOAR connectors are fetched (one repository per app). |
| `ATLAS_AGENT_ROLE` | `agent` (hosted) or `agent_local` (Ollama): the chat model. |
| `ATLAS_EXTRACT_ROLE` | `extract` (hosted), `extract_local` (Ollama), or `extract_session` (answers written in a Claude Code session, see below). |
| `ATLAS_LICENCE_ROLE` | `licence` (hosted) or `licence_session`. |

You can also pick the model for each role on the **Settings** page. It writes `config/models.yaml` and `.env`, and shows secrets only as their last 4 characters.

Other files in `config/`:

| File | Holds |
|---|---|
| `sources/*.yaml` | One profile per source: where it is fetched from and which files mean what. Add a platform by adding a profile; no code changes. |
| `products.yaml` | Focus products and their aliases, which are read in depth. |
| `taxonomy.yaml` | The fixed list of use-case types and actions. |
| `licensing_sources.yaml` | Vendor pricing and permission pages, by product. |
| `priority.yaml` | Priority weights and licence-access values. |
| `glossary.yaml` | The terms the chat defines. |
| `models.yaml` | The model, limits and prices for each role. |

### Splunk add-ons

Splunk add-ons cannot be downloaded without a Splunkbase login. Put each unpacked add-on folder in `data/splunk/`, for example `data/splunk/Splunk_TA_okta/default/app.conf`. While the folder is empty, Splunk shows as "not indexed yet": unknown, not a gap.

## Load the data

```bash
uv run atlas ingest            # every source; the first run clones the repositories (several GB)
```

What a run does:
1. It reads every integration's listing by rules, with no LLM (about 2,000 integrations). This is the catalog.
2. It reads the integrations chosen for a deep read (none on a fresh database) with the `extract` model.
3. It reads the vendor licence pages.
4. It computes the priorities.

Later runs only read new or changed integrations again.

Useful options:

```bash
uv run atlas ingest --source elastic --limit 20   # one source, up to 20 integrations: a quick test
uv run atlas ingest --selected                    # only the integrations chosen on the Deep parse page
uv run atlas ingest --unit elastic:packages/okta  # only this integration (see below)
uv run atlas ingest --offline                     # read what was fetched before, no network
uv run atlas ingest --offline --reextract         # read every integration again, e.g. after a rule change
uv run atlas derive                               # recompute licences and priorities only
```

### Ingest only some integrations

A full ingest downloads several GB. On a fresh setup you can start small in four ways.

**From a list, in the app.** On the Sources page, "Choose integrations" lists everything a source offers, ingested or not. Search it, tick the ones you want and press "Ingest". On a fresh setup press "Get the list" first: it downloads the source's files but ingests nothing. The same from the command line:

```bash
uv run atlas ingest --list-only --source elastic   # download and list, ingest nothing
uv run atlas available elastic --search okta       # prints SOURCE:KEY and the name
uv run atlas ingest --offline --unit elastic:packages/okta
```

**A few per source.** `--limit N` reads at most N integrations of each source: those already indexed, then your Deep parse choices, then focus products, then the rest in folder order. Nothing is removed. The "Run ingest" dialog on the Sources page asks for the same number (20 to start with). Single-repository sources still download the repository's index and the files the profile needs; only N are read and stored.

```bash
uv run atlas ingest --source elastic --limit 10
uv run atlas ingest --source sentinel --source splunk_soar --limit 5
uv run atlas derive
```

**Exact integrations by name.** `--unit SOURCE:KEY` reads just the integrations you name; repeat it for several. Add `--deep` to also have the model read them in depth (it adds them to the Deep parse selection first).

```bash
uv run atlas ingest --unit elastic:packages/okta \
                    --unit "sentinel:Solutions/Okta Single Sign-On" \
                    --unit splunk_soar:okta
uv run atlas ingest --unit splunk_soar:crowdstrikeoauth --deep
```

The key is the integration's folder in its source:

| Source id | Key | Example |
|---|---|---|
| `elastic` | `packages/<package>` | `elastic:packages/okta` |
| `sentinel` | `Solutions/<solution folder>` (quote it: it has spaces) | `"sentinel:Solutions/Okta Single Sign-On"` |
| `splunk_soar` | the app's repository name | `splunk_soar:okta` |
| `datadog` | `<repository>/<integration folder>` | `datadog:integrations-core/nginx` |
| `splunk_addons` | the add-on folder in `data/splunk/` | `splunk_addons:Splunk_TA_okta` |

For Splunk SOAR and Datadog only the named repositories are cloned, so this is the lightest start. A key that does not exist is reported as `not_found` in the run summary. `--unit` cannot be combined with `--selected` or `--limit`; with `--source`, every unit must belong to a source named there.

**Chosen in the app.** Fill the catalog of one source (rules only, no model), choose integrations on the **Deep parse** page (platform, then product, then integrations), and start the read there or with `uv run atlas ingest --selected`.

```bash
uv run atlas ingest --source elastic
```

Deep reads need a model: set `ANTHROPIC_API_KEY`, or answer the saved requests as described next.

### Without an API key: answers from a Claude Code session

With `ATLAS_EXTRACT_ROLE=extract_session` or `ATLAS_LICENCE_ROLE=licence_session`, each LLM request is saved to `data/llm_outbox/<id>.request.json` and `.prompt.md` instead of being sent.

1. Write each answer to `<id>.answer.json`.
2. Run `uv run atlas extract answers` to check and store the answers.
3. Run `uv run atlas ingest --offline` (or `atlas derive`) again to use them.

`uv run atlas extract pending` lists the requests that are still waiting.

## Run

Use two terminals:

```bash
make serve     # API on http://localhost:8010   (= uv run atlas serve)
make web       # web app on http://localhost:5173 (= npm run dev --prefix frontend)
```

Open http://localhost:5173: it starts on the map of products and platforms, and the chat is under Ask. The web app calls the API at `http://localhost:8010`; set `VITE_API_URL` to change that.

From the command line:

```bash
uv run atlas ask "Which platforms implement CrowdStrike alert ingestion, and with which APIs?"
```

The API documents itself at http://localhost:8010/docs. Main routes: `POST /ask`, `POST /brief`, `GET /products/{name}`, and the data, sources, runs and settings routes listed in `plan.md` §7.5.

### Everything in Docker

`docker compose up -d --build` starts the database, the API (on 8010) and the built web app (on 5173). Then run the migrations and the ingest inside the API container:

```bash
docker compose exec api atlas db upgrade
docker compose exec api atlas ingest
```

## Check and test

```bash
make check          # ruff lint and format check, then pytest without network or LLM tests
make test-all       # also the tests marked network and llm (they need access and keys)
cd frontend && npx tsc -b   # type-check the web app
```

The tests use their own database, `atlas_test`, on the same server. Run one test session at a time, or give each its own database: `ATLAS_TEST_DB=atlas_test_b uv run pytest tests/api`. Start them about 25 seconds apart, because both create the shared read-only role.

### Measure accuracy

```bash
uv run atlas eval                # everything; asks 50 questions, so it takes a while on a local model
uv run atlas eval --extraction   # extraction, product grouping and stored quotes only (no model)
uv run atlas eval --cost         # model calls, tokens and cost
```

It compares the index and the answers with the labels in `eval/` and writes `eval/report.md`. To check a label, open the file and line in its `at` field, correct it if needed, then set `status` to `checked` and put your name in `checked_by`.

## Start fresh

To delete all indexed data and begin again:

```bash
docker compose down -v      # stop the database and delete its volume (every table and run)
rm -rf data/repos data/files data/llm_outbox   # fetched repositories, saved pages, waiting LLM requests
make up && make migrate     # an empty database with the schema and the agent role
uv run atlas ingest         # fetch and read everything again
```

What to keep:
- Keep `data/splunk/` if you put add-on packages there.
- Keep `data/llm_outbox/*.answer.json` if you wrote session answers you want to reuse.
- To reset only the database and keep the fetched repositories, run just the first and third lines, then `uv run atlas ingest --offline`.

## Troubleshooting

| Problem | Fix |
|---|---|
| `port 5433 is already allocated` | Another Postgres uses it. Stop it, or change the port in `docker-compose.yml` and in both URLs in `.env`. |
| `atlas config check` lists problems | Each line names the file and field; fix them and run it again. |
| The chat says a model is unavailable | Check the key on the Settings page ("Test connection"), or start Ollama and pull the model. |
| Extraction or licences never finish, and `atlas extract pending` lists requests | A `*_session` role is set: answer the outbox requests (see above), or switch to a hosted or local role. |
| GitHub rate limit while fetching SOAR apps | Set `GITHUB_TOKEN` in `.env`. |
| Splunk shows "not indexed yet" | Add unpacked add-ons to `data/splunk/` and run `atlas ingest --source splunk_addons`. |

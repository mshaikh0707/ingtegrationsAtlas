# IntegrationAtlas: Architecture

*Crest Data Hackathon 2.0 · one-page architecture note · 20 Dec 2026*

## Problem

Security and observability platforms publish thousands of integrations. What those integrations know (use cases, API calls, field mappings, error handling, licence needs) is spread across code, manifests and docs in many formats. IntegrationAtlas puts all of it into one cited map, and an agent answers questions about it. Every claim links to the file and lines it came from.

## Architecture

```mermaid
flowchart TB
  CFG["Config (YAML only)<br/>source profiles · products · taxonomy · licensing sources · models · weights"]
  subgraph ING["Ingestion (writes only)"]
    direction LR
    F["Fetch + discover<br/>git · GitHub org · archive · docs<br/>skip unchanged units"] --> R["Rules-first read<br/>format readers + profile rules"]
    R --> L["LLM fill (gaps only)<br/>trimmed excerpts · quote-checked"]
    L --> N["Normalise + store<br/>products · use cases · endpoints"]
  end
  DB[("Postgres + pgvector<br/>relations · evidence · vectors · views · traces")]
  GW["LLM gateway<br/>hosted or Ollama · model per role"]
  AG["Agent (reads only)<br/>11 tools incl. read-only SQL · cites every claim"]
  API["FastAPI<br/>POST /ask · /brief · /coverage · /runs · /files"]
  UI["React UI<br/>Chat · Coverage · Runs · Build brief"]
  CFG --> ING
  N -- "facts + evidence" --> DB
  L --> GW
  DB -- "read-only views" --> AG
  AG --> GW
  AG --> API --> UI
```

## Three layers, one shared store

| Layer | Owns | Never does |
|---|---|---|
| Ingestion | Fetching sources, reading files, extracting facts with evidence, normalising, writing the store | Answering questions |
| Store | Facts, relations, evidence, chunks with full-text and vector indexes, derived views, run traces | Calling models |
| Agent + API + UI | Planning, tool calls over read-only views, cited answers, screens | Writing facts |

The layers share only the database schema, so either side can be rebuilt or rerun on its own.

## Why Postgres + pgvector

The brief's questions are counts, joins, set differences and negative filters ("integrations with no retry logic", "SIEM but no SOAR"). SQL answers these exactly, and vector search alone cannot. Full-text (`tsvector`) and vectors (`pgvector`) live in the same database, so hybrid search needs no extra service. A read-only role with a timeout makes agent-written SQL safe. A graph database was rejected: two or three joins cover every multi-hop question, and a graph database would cost setup time.

## Generic ingestion: onboarding with no code

- **No per-platform code.** A platform is a YAML source profile: fetch mode, integration globs, file roles, optional extraction rules, and an LLM hint. The code knows only file formats, and a test fails the build if any platform name appears in backend code.
- **Two layers.** The **catalog** layer lists every integration in a source from manifests and changelogs, with zero LLM tokens; this gives real counts and gaps. The **deep** layer adds LLM extraction for about 20 focus products.
- **Only new work.** Each integration's fingerprint covers its files, its profile and the extractor version. A re-run skips anything unchanged.
- **New platform:** `atlas profile suggest` drafts a profile, `atlas profile test` checks it on samples, then `atlas ingest`. New products, use-case types, models and licensing sources are also config-only.

## Agent and citations

One tool-use loop runs through the LLM gateway, with 11 general tools: resolve, find integrations, integration detail, mapping comparison, coverage, chronology, priorities, licensing, read-only SQL over documented views, hybrid search, and read source. It makes up to 10 calls per question. Every tool row carries `evidence_id`s. The answer must cite one per claim, and the server drops any citation that no tool returned in that run. With no evidence, the agent says the data does not cover the question. The same engine serves `POST /ask` and the chat.

## Token strategy

- The catalog layer uses no LLM.
- Profile rules fill structured fields before any LLM call.
- The LLM gets trimmed excerpts only (code near HTTP, retry and paging logic; doc sections on permissions and setup), and fills only the missing fields.
- Results are cached by content hash, and unchanged integrations are never re-sent.
- Embeddings run locally by default.
- Measured numbers (total tokens, tokens per deep integration, and savings from rules) are in `eval/report.md`.

## Trade-offs, and what we would do next

- **Generic profiles versus per-platform parsers.** Profiles can read slightly less detail, but adding a platform needs no code. Profile tests and the LLM fill close most of the gap.
- **Depth only for focus products.** This keeps cost and time down. Off-list products still answer from the catalog.
- **Local models are supported but weaker** at tool use. The demo uses a hosted model.
- **With more time:** scheduled re-ingest with a change digest, more platforms through profiles, reviewer feedback on extracted facts, and an MCP server so other agents can query the atlas.

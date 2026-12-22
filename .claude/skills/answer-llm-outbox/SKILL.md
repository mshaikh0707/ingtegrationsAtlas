---
name: answer-llm-outbox
description: Answer IntegrationAtlas model requests saved in the session outbox (data/llm_outbox) when a role in .env uses a session/ model instead of a provider. Use when an ingest reports requests waiting, when asked to "answer the waiting requests", or when extraction or licensing results are missing because no model is configured.
---

# Answer the LLM outbox

A role whose model starts with `session/` never calls a provider. The gateway saves each request to `data/llm_outbox/<id>.request.json` (with a readable `<id>.prompt.md`) and the run moves on. This session answers them.

## Steps

1. List what is waiting:
   ```bash
   uv run atlas extract pending
   ```
2. For each id, read `<id>.prompt.md` (or the messages in `<id>.request.json`) and the JSON schema in the request.
3. Write `<id>.answer.json`: JSON that matches the schema exactly, nothing else in the file.
4. Store the answers; this validates each against its schema and puts it in the LLM cache:
   ```bash
   uv run atlas extract answers
   ```
   Fix and rewrite any answer it reports as a problem.
5. Use them: `uv run atlas ingest --selected` for deep extraction requests, or `uv run atlas ingest --offline` and `uv run atlas derive` for licensing requests. The run reads the cached answers.

## How to answer

- Answer only from the text in the request. Every value needs a quote that appears word for word in the cited file; the extractor drops values whose quote is not found.
- Unknown is an answer: use `unknown`, `none_found` or `null` when the text does not say.
- Use the taxonomy values given in the prompt (use-case types, actions, auth, pagination, rate limit, schemas); never invent a new value.
- Keep `raw_name` exactly as written in the source.
- Use the `integration-expertise` skill to read the files correctly, not to add facts the files don't state.

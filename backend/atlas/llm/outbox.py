"""Requests for an offline model, saved for a person or another session to answer.

A role whose model starts with `session/` never calls a provider. When its answer is not in
llm_cache, the gateway saves the request here. `atlas extract answers` checks each written
answer against the request's schema and stores it in llm_cache under the same key, so the
next run finds it.
"""

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel

from atlas.llm import cache
from atlas.settings import get_settings

REQUEST = ".request.json"
PROMPT = ".prompt.md"
ANSWER = ".answer.json"


def folder() -> Path:
    return get_settings().data_dir / "llm_outbox"


def request_id(model: str, cache_key: str) -> str:
    return hashlib.sha256(f"{model}\n{cache_key}".encode()).hexdigest()[:16]


def save(
    model: str, role: str, cache_key: str, messages: list[dict], schema: type[BaseModel] | None
) -> Path:
    """Write the request as JSON, and its messages as Markdown to read. Returns the JSON path."""
    out = folder()
    out.mkdir(parents=True, exist_ok=True)
    rid = request_id(model, cache_key)
    body = {
        "id": rid,
        "model": model,
        "role": role,
        "cache_key": cache_key,
        "schema": schema.__name__ if schema else None,
        "json_schema": schema.model_json_schema() if schema else None,
        "messages": messages,
    }
    (out / f"{rid}{REQUEST}").write_text(json.dumps(body, indent=1), encoding="utf-8")
    prompt = "\n\n".join(f"## {m['role']}\n\n{m['content']}" for m in messages)
    reply = f"Answer in {rid}{ANSWER}" + (
        f", as one {schema.__name__} JSON object." if schema else "."
    )
    (out / f"{rid}{PROMPT}").write_text(
        f"# Request {rid} ({role})\n\n{reply}\n\n{prompt}\n", "utf-8"
    )
    return out / f"{rid}{REQUEST}"


def pending() -> list[dict]:
    """Saved requests that have no answer file yet."""
    out = folder()
    if not out.is_dir():
        return []
    found = []
    for path in sorted(out.glob(f"*{REQUEST}")):
        rid = path.name.removesuffix(REQUEST)
        if not (out / f"{rid}{ANSWER}").exists():
            found.append(json.loads(path.read_text("utf-8")))
    return found


def store(schemas: dict[str, type[BaseModel]]) -> tuple[list[str], list[str]]:
    """Store every answered request in llm_cache. Returns the stored ids and the problems.

    An answer must parse as JSON and match the request's schema; a stored pair is removed.
    """
    stored: list[str] = []
    problems: list[str] = []
    out = folder()
    for answer in sorted(out.glob(f"*{ANSWER}")) if out.is_dir() else []:
        rid = answer.name.removesuffix(ANSWER)
        request_path = out / f"{rid}{REQUEST}"
        if not request_path.exists():
            problems.append(f"{answer.name}: no request {request_path.name}")
            continue
        request = json.loads(request_path.read_text("utf-8"))
        try:
            data = json.loads(answer.read_text("utf-8"))
            schema = schemas.get(request["schema"] or "")
            if request["schema"] and schema is None:
                raise ValueError(f"no schema named {request['schema']}")
            if schema:
                data = schema.model_validate(data).model_dump(mode="json")
        except ValueError as e:  # JSON and validation errors are both ValueErrors
            problems.append(f"{answer.name}: {e}")
            continue
        cache.put(
            request["model"], request["cache_key"], {"text": None, "data": data, "tool_calls": []}
        )
        for path in (request_path, answer, out / f"{rid}{PROMPT}"):
            path.unlink(missing_ok=True)
        stored.append(rid)
    return stored, problems

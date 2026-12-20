"""LLM response cache in Postgres, keyed by model and the caller's content key."""

import hashlib

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from atlas.store.db import writer_engine


def _key(model: str, cache_key: str) -> str:
    return hashlib.sha256(f"{model}\n{cache_key}".encode()).hexdigest()


def get(model: str, cache_key: str) -> dict | None:
    with writer_engine().connect() as c:
        return c.execute(
            text("SELECT response FROM llm_cache WHERE key = :k"), {"k": _key(model, cache_key)}
        ).scalar_one_or_none()


def put(model: str, cache_key: str, response: dict) -> None:
    stmt = text(
        "INSERT INTO llm_cache (key, model, response) VALUES (:k, :m, :r) "
        "ON CONFLICT (key) DO UPDATE SET response = EXCLUDED.response, created_at = now()"
    ).bindparams(bindparam("r", type_=JSONB))
    with writer_engine().begin() as c:
        c.execute(stmt, {"k": _key(model, cache_key), "m": model, "r": response})

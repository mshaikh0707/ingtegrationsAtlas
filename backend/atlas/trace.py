"""Run tracing: one `run` row per job, with its LLM and tool calls.

Rows are committed as they happen, so a failed run still shows what it did.
"""

import contextvars
import itertools
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from ulid import ULID

from atlas.store.db import writer_engine

log = logging.getLogger(__name__)

RunKind = Literal["ingest", "ask", "eval", "brief"]


class RunUsage(BaseModel):
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_ms: int


class Run:
    def __init__(self, kind: RunKind) -> None:
        self.id = f"run_{ULID()}"
        self.kind = kind
        self.counts: dict[str, Any] = {}
        self.sources_read: list[Any] = []
        self._seq = itertools.count(1)
        self._started = time.perf_counter()

    def usage(self) -> RunUsage:
        with writer_engine().connect() as c:
            row = c.execute(
                text(
                    "SELECT COALESCE(sum(input_tokens), 0), COALESCE(sum(output_tokens), 0), "
                    "COALESCE(sum(cost_usd), 0) FROM llm_call WHERE run_id = :id"
                ),
                {"id": self.id},
            ).one()
        return RunUsage(
            input_tokens=row[0],
            output_tokens=row[1],
            cost_usd=float(row[2]),
            latency_ms=int((time.perf_counter() - self._started) * 1000),
        )


_current: contextvars.ContextVar[Run | None] = contextvars.ContextVar("atlas_run", default=None)


def current() -> Run | None:
    """The active run. Worker threads only see it when started with `copy_context().run`."""
    return _current.get()


def _write(sql: str, json_cols: tuple[str, ...], **params: Any) -> None:
    stmt = text(sql)
    if json_cols:
        stmt = stmt.bindparams(*(bindparam(c, type_=JSONB(none_as_null=True)) for c in json_cols))
    with writer_engine().begin() as c:
        c.execute(stmt, params)


@contextmanager
def run(kind: RunKind, input: dict | None = None) -> Iterator[Run]:
    r = Run(kind)
    _write(
        "INSERT INTO run (id, kind, input) VALUES (:id, :kind, :input)",
        ("input",),
        id=r.id,
        kind=kind,
        input=input,
    )
    token = _current.set(r)
    status, error = "ok", None
    try:
        yield r
    except BaseException as e:
        status, error = "failed", f"{type(e).__name__}: {e}"
        raise
    finally:
        _current.reset(token)
        _write(
            "UPDATE run SET ended_at = now(), status = :status, error = :error, "
            "input_tokens = :input_tokens, output_tokens = :output_tokens, cost_usd = :cost_usd, "
            "latency_ms = :latency_ms, counts = :counts, sources_read = :sources_read "
            "WHERE id = :id",
            ("counts", "sources_read"),
            id=r.id,
            status=status,
            error=error,
            counts=r.counts or None,
            sources_read=r.sources_read or None,
            **r.usage().model_dump(),
        )


def llm_call(
    *,
    role: str,
    model: str,
    prompt: Any,
    response: Any,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cost_usd: float = 0.0,
    latency_ms: int = 0,
    cache_hit: bool = False,
    integration_id: int | None = None,
) -> None:
    r = current()
    if r is None:
        log.warning("LLM call for role %s made outside a run; not traced", role)
        return
    _write(
        "INSERT INTO llm_call (run_id, role, model, prompt, response, input_tokens, "
        "output_tokens, cost_usd, latency_ms, cache_hit, integration_id) VALUES (:run_id, :role, "
        ":model, :prompt, :response, :input_tokens, :output_tokens, :cost_usd, :latency_ms, "
        ":cache_hit, :integration_id)",
        ("prompt", "response"),
        run_id=r.id,
        role=role,
        model=model,
        prompt=prompt,
        response=response,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
        latency_ms=latency_ms,
        cache_hit=cache_hit,
        integration_id=integration_id,
    )


def tool_call(
    *,
    tool: str,
    args: dict,
    row_count: int | None = None,
    evidence_ids: list[int] | None = None,
    latency_ms: int | None = None,
    error: str | None = None,
) -> int | None:
    """Record a tool call and return its sequence number within the run."""
    r = current()
    if r is None:
        log.warning("tool call %s made outside a run; not traced", tool)
        return None
    seq = next(r._seq)
    _write(
        "INSERT INTO tool_call (run_id, seq, tool, args, row_count, evidence_ids, latency_ms, "
        "error) VALUES (:run_id, :seq, :tool, :args, :row_count, :evidence_ids, :latency_ms, "
        ":error)",
        ("args",),
        run_id=r.id,
        seq=seq,
        tool=tool,
        args=args,
        row_count=row_count,
        evidence_ids=evidence_ids or [],
        latency_ms=latency_ms,
        error=error,
    )
    return seq

"""What the system did: GET /runs, GET /runs/{id}, and POST /ingest, which starts a run."""

import logging
import queue
import threading

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import text

from atlas.api.evidence import evidence_rows
from atlas.api.schemas import IngestRequest, IngestStarted, RunDetail, RunSummary
from atlas.config.loader import get_config
from atlas.ingest.pipeline import IngestBusy, ingest, parse_units
from atlas.store.db import writer_engine
from atlas.trace import RunKind

log = logging.getLogger(__name__)

router = APIRouter()

MAX_CALLS = 500  # LLM or tool calls shown for one run
SUMMARY = (
    "id, kind, started_at, ended_at, status, input, error, input_tokens, output_tokens, "
    "cost_usd::float8 AS cost_usd, latency_ms, counts"
)


def last_run(kind: RunKind) -> RunSummary | None:
    with writer_engine().connect() as c:
        row = (
            c.execute(
                text(f"SELECT {SUMMARY} FROM run WHERE kind = :k ORDER BY started_at DESC LIMIT 1"),
                {"k": kind},
            )
            .mappings()
            .one_or_none()
        )
    return RunSummary(**row) if row else None


@router.get("/runs")
def runs(kind: RunKind | None = None, limit: int = Query(50, ge=1, le=500)) -> list[RunSummary]:
    where = "WHERE kind = :kind" if kind else ""
    with writer_engine().connect() as c:
        rows = c.execute(
            text(f"SELECT {SUMMARY} FROM run {where} ORDER BY started_at DESC LIMIT :limit"),
            {"kind": kind, "limit": limit},
        ).mappings()
        return [RunSummary(**r) for r in rows]


@router.get("/runs/{run_id}")
def run_detail(run_id: str) -> RunDetail:
    p = {"id": run_id, "max": MAX_CALLS}
    with writer_engine().connect() as c:
        row = (
            c.execute(text(f"SELECT {SUMMARY}, sources_read FROM run WHERE id = :id"), p)
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise HTTPException(404, f"No run has id '{run_id}'.")
        llm_calls = c.execute(
            text(
                "SELECT id, role, model, prompt, response, input_tokens, output_tokens, "
                "cost_usd::float8 AS cost_usd, latency_ms, cache_hit, integration_id, at "
                "FROM llm_call WHERE run_id = :id ORDER BY id LIMIT :max"
            ),
            p,
        ).mappings()
        llm_calls = [dict(x) for x in llm_calls]
        tool_calls = [
            dict(x)
            for x in c.execute(
                text(
                    "SELECT seq, tool, args, row_count, evidence_ids, latency_ms, error, at "
                    "FROM tool_call WHERE run_id = :id ORDER BY seq LIMIT :max"
                ),
                p,
            ).mappings()
        ]
        evidence = {
            i: e.model_dump()
            for i, e in evidence_rows(c, (e for t in tool_calls for e in t["evidence_ids"])).items()
        }
    for t in tool_calls:
        t["evidence"] = [evidence[e] for e in dict.fromkeys(t["evidence_ids"]) if e in evidence]
    return RunDetail(**row, llm_calls=llm_calls, tool_calls=tool_calls)


@router.post("/ingest", status_code=202)
def start_ingest(body: IngestRequest) -> IngestStarted:
    """Start an ingest in the background and return its run id at once."""
    known = get_config().profiles
    if unknown := sorted(set(body.source_ids) - known.keys()):
        raise HTTPException(
            422, f"Unknown source: {', '.join(unknown)}. Sources: {', '.join(sorted(known))}."
        )
    if body.selected_only and body.limit:
        raise HTTPException(422, "Use a limit or the chosen integrations, not both.")
    if body.units:
        if body.selected_only or body.limit:
            raise HTTPException(
                422, "Name integrations, or use a limit or the selection, not both."
            )
        try:
            named = parse_units(get_config(), body.units)
        except ValueError as e:
            raise HTTPException(422, f"{e}.") from None
        if body.source_ids and (outside := sorted(named.keys() - set(body.source_ids))):
            raise HTTPException(422, f"units names a source not in source_ids: {outside[0]}.")
    elif body.deep:
        raise HTTPException(422, "A deep read needs the integrations named in units.")
    if body.list_only and (
        body.units or body.selected_only or body.limit or body.offline or body.reextract
    ):
        raise HTTPException(422, "list_only takes only source_ids.")
    if body.selected_only:
        with writer_engine().connect() as c:
            chosen = c.execute(text("SELECT DISTINCT source_id FROM deep_selection")).scalars()
            if not set(chosen) & (set(body.source_ids) or known.keys()):
                raise HTTPException(422, "No integration is chosen for a deep read.")
    started: queue.Queue[str | Exception] = queue.Queue(maxsize=1)

    def report(outcome: str | Exception) -> None:
        try:
            started.put_nowait(outcome)
        except queue.Full:  # the run had started; its row has the outcome
            pass

    def work() -> None:
        try:
            ingest(
                body.source_ids or None,
                reextract=body.reextract,
                selected_only=body.selected_only,
                limit=body.limit,
                units=body.units or None,
                deep=body.deep,
                offline=body.offline,
                list_only=body.list_only,
                on_start=report,
            )
        except IngestBusy as e:
            report(e)
        except Exception as e:
            log.exception("the ingest failed")
            report(e)

    threading.Thread(target=work, name="ingest", daemon=True).start()
    try:
        outcome = started.get(timeout=60)
    except queue.Empty:
        raise HTTPException(504, "The ingest did not start within a minute.") from None
    if isinstance(outcome, IngestBusy):
        raise HTTPException(409, str(outcome))
    if isinstance(outcome, Exception):
        raise HTTPException(500, f"The ingest could not start ({type(outcome).__name__}).")
    return IngestStarted(run_id=outcome)

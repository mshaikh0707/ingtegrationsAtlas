"""Integrations chosen for a deep read: GET, POST /selection and DELETE /selection/{id}.

The catalog read lists every integration; a deep read sends a chosen few to the extraction
model. `POST /ingest` with `selected_only` reads just these.
"""

from typing import Any

from fastapi import APIRouter, HTTPException
from sqlalchemy import text

from atlas.api.routes_runs import SUMMARY
from atlas.api.schemas import (
    RunSummary,
    SelectionChange,
    SelectionRequest,
    SelectionResponse,
    SelectionRow,
    SelectionStatus,
)
from atlas.config.loader import get_config
from atlas.llm import outbox
from atlas.llm.gateway import OFFLINE_PREFIX, WAITING
from atlas.settings import get_settings
from atlas.store.db import writer_engine

router = APIRouter()

ROWS = """
SELECT d.source_id, d.unit_key, d.selected_at, d.parsed_at, d.last_error, d.last_counts,
       v.integration_id, v.name, v.platform, v.products, v.layer,
       (SELECT count(*) FROM use_case u WHERE u.integration_id = v.integration_id) AS use_cases,
       (SELECT count(*) FROM api_endpoint p WHERE p.integration_id = v.integration_id) AS endpoints,
       (SELECT count(*) FROM field_mapping m WHERE m.integration_id = v.integration_id)
         AS mappings
FROM deep_selection d
LEFT JOIN integration i ON i.source_id = d.source_id AND i.unit_key = d.unit_key
LEFT JOIN v_integration v ON v.integration_id = i.id
ORDER BY v.platform, lower(v.name), d.unit_key
"""


def _status(r: Any) -> SelectionStatus:
    if r.last_error:
        return "waiting" if r.last_error.startswith(WAITING) else "failed"
    return "parsed" if r.parsed_at else "queued"


@router.get("/selection")
def selection() -> SelectionResponse:
    """The integrations chosen for a deep read, the model that reads them, and any ingest now."""
    role = get_settings().extract_role
    model = get_config().models.roles[role].model
    with writer_engine().connect() as c:
        rows = c.execute(text(ROWS)).all()
        running = c.execute(
            text(
                f"SELECT {SUMMARY} FROM run WHERE kind = 'ingest' AND status = 'running' "
                "ORDER BY started_at DESC LIMIT 1"
            )
        ).first()
    return SelectionResponse(
        extract_role=role,
        extract_model=model,
        offline=model.startswith(OFFLINE_PREFIX),
        waiting_answers=len(outbox.pending()),
        running=RunSummary(**running._mapping) if running else None,
        rows=[
            SelectionRow(
                integration_id=r.integration_id,
                source_id=r.source_id,
                unit_key=r.unit_key,
                name=r.name,
                platform=r.platform,
                products=list(r.products or []),
                layer=r.layer,
                use_cases=r.use_cases,
                endpoints=r.endpoints,
                mappings=r.mappings,
                selected_at=r.selected_at,
                parsed_at=r.parsed_at,
                status=_status(r),
                last_error=r.last_error,
                last_counts=r.last_counts,
            )
            for r in rows
        ],
    )


@router.post("/selection")
def add_to_selection(body: SelectionRequest) -> SelectionChange:
    """Choose integrations for a deep read. Ones already chosen stay as they are."""
    ids = sorted(set(body.integration_ids))
    with writer_engine().begin() as c:
        found = c.execute(
            text("SELECT id, source_id, unit_key FROM integration WHERE id = ANY(:ids)"),
            {"ids": ids},
        ).all()
        added = 0
        for r in found:
            added += c.execute(
                text(
                    "INSERT INTO deep_selection (source_id, unit_key) VALUES (:s, :u) "
                    "ON CONFLICT DO NOTHING"
                ),
                {"s": r.source_id, "u": r.unit_key},
            ).rowcount
    unknown = sorted(set(ids) - {r.id for r in found})
    if not found:
        raise HTTPException(404, f"No integration with id {', '.join(map(str, unknown))}.")
    return SelectionChange(added=added, unknown=unknown)


@router.delete("/selection/{source_id}/{unit_key:path}", status_code=204)
def remove_from_selection(source_id: str, unit_key: str) -> None:
    """Stop reading one integration in depth. What its deep reads found stays stored."""
    with writer_engine().begin() as c:
        gone = c.execute(
            text("DELETE FROM deep_selection WHERE source_id = :s AND unit_key = :u"),
            {"s": source_id, "u": unit_key},
        ).rowcount
    if not gone:
        raise HTTPException(404, f"{source_id}/{unit_key} is not chosen for a deep read.")

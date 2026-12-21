"""Evidence rows as the API returns them, each with a link to open."""

from collections.abc import Iterable

from sqlalchemy import Connection, text

from atlas.agent.citations import local_link
from atlas.api.schemas import EvidenceRow


def evidence_rows(c: Connection, ids: Iterable[int | None]) -> dict[int, EvidenceRow]:
    """The evidence rows with these ids, by id. Ids not found are left out."""
    wanted = sorted({i for i in ids if i is not None})
    if not wanted:
        return {}
    rows = c.execute(
        text(
            "SELECT id, source_id, path, line_start, line_end, url, quote "
            "FROM evidence WHERE id = ANY(:ids)"
        ),
        {"ids": wanted},
    )
    return {
        r.id: EvidenceRow(
            **r._mapping,
            link=r.url or local_link(r.source_id, r.path, r.line_start, r.line_end),
        )
        for r in rows
    }

"""What is indexed: GET /coverage, /stats and /files/... (the stored source files)."""

import re
from typing import get_args

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy import text

from atlas.agent.args import Category
from atlas.agent.tools import index_size
from atlas.api.routes_runs import last_run
from atlas.api.schemas import CoverageCell, CoverageResponse, StatsResponse
from atlas.config.loader import get_config
from atlas.ingest.fetch.base import files_dir
from atlas.settings import get_settings
from atlas.store.db import agent_engine

router = APIRouter()

# Parent folders, Windows separators and drive letters, absolute paths, NUL.
UNSAFE_PATH = re.compile(r"(^|/)\.\.(/|$)|\\|:|^/|\x00")


def platforms() -> list[str]:
    """Every configured platform that integrations are read from, indexed yet or not."""
    return sorted({p.platform for p in get_config().profiles.values() if p.roles})


@router.get("/coverage")
def coverage(focus_only: bool = True, category: Category | None = None) -> CoverageResponse:
    where, values = [], {}
    if focus_only:
        where.append("is_focus")
    if category:
        where.append("category = :category")
        values["category"] = category
    with agent_engine().connect() as c:
        rows = c.execute(
            text(
                "SELECT product, is_focus, platform, category, integrations, use_cases, "
                f"evidence_id FROM v_coverage WHERE {' AND '.join(where) or 'true'} "
                "ORDER BY product, platform, category"
            ),
            values,
        ).all()
        focus = set(
            c.execute(text("SELECT DISTINCT product FROM v_alias WHERE is_focus")).scalars()
        )
        sizes = index_size(c)
    named = focus | {r.product for r in rows} if not focus_only else focus
    products = sorted(named, key=lambda p: (p not in focus, p.lower()))
    cells = [
        CoverageCell(
            product=r.product,
            platform=r.platform,
            category=r.category,
            integrations=r.integrations,
            use_cases=r.use_cases,
            evidence_id=r.evidence_id,
        )
        for r in rows
    ]
    every = platforms()
    totals = {p: sizes.get(p, 0) for p in every}
    return CoverageResponse(platforms=every, products=products, cells=cells, totals=totals)


@router.get("/stats")
def stats() -> StatsResponse:
    with agent_engine().connect() as c:

        def grouped(sql: str) -> dict[str, int]:
            return {str(k): int(n) for k, n in c.execute(text(sql))}

        by_platform = index_size(c)
        by_layer = grouped("SELECT layer, count(*) FROM v_integration GROUP BY 1 ORDER BY 1")
        by_category = grouped(
            "SELECT category, count(DISTINCT integration_id) FROM v_use_case "
            "WHERE category IS NOT NULL GROUP BY 1 ORDER BY 1"
        )
        mappings = grouped(
            "SELECT platform, count(DISTINCT mapping_id) FROM v_field_mapping GROUP BY 1 ORDER BY 1"
        )
        endpoints = c.execute(
            text("SELECT count(DISTINCT endpoint_id) FROM v_endpoint")
        ).scalar_one()
        products = c.execute(
            text("SELECT count(DISTINCT p) FROM v_integration, unnest(products) AS p")
        ).scalar_one()
        focus = c.execute(
            text("SELECT count(DISTINCT product) FROM v_alias WHERE is_focus")
        ).scalar_one()
    return StatsResponse(
        integrations=sum(by_platform.values()),
        products=products,
        focus_products=focus,
        platforms=platforms(),
        by_platform=by_platform,
        by_layer=by_layer,
        by_category={x: by_category.get(x, 0) for x in get_args(Category)},
        field_mappings=mappings,
        endpoints=endpoints,
        last_ingest=last_run("ingest"),
    )


@router.get("/files/{source_id}/{path:path}", response_class=PlainTextResponse)
def stored_file(
    source_id: str,
    path: str,
    start: int | None = Query(None, ge=1, description="First line, from 1"),
    end: int | None = Query(None, ge=1, description="Last line"),
) -> PlainTextResponse:
    """A stored source file, or some of its lines, as plain text."""
    if source_id not in get_config().profiles:
        raise HTTPException(404, f"No source is named '{source_id}'.")
    if not path or UNSAFE_PATH.search(path):
        raise HTTPException(400, "That path is not allowed.")
    base = files_dir(source_id, get_settings().data_dir).resolve()
    target = (base / path).resolve()
    if not target.is_relative_to(base) or not target.is_file():
        raise HTTPException(404, "No such file.")
    content = target.read_bytes().decode("utf-8-sig", "replace")
    if start or end:
        lines = content.splitlines()
        content = "\n".join(lines[(start or 1) - 1 : end or len(lines)])
    # Downloaded files are someone else's: shown as text, never run as a page.
    headers = {"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'"}
    return PlainTextResponse(content, headers=headers)

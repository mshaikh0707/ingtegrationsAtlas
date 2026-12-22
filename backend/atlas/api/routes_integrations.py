"""Indexed integrations: GET /integrations (search and filter) and GET /integrations/{id}."""

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import Connection, text

from atlas.agent.args import Category
from atlas.agent.citations import local_link
from atlas.api.evidence import evidence_rows
from atlas.api.schemas import (
    EndpointRow,
    ErrorHandling,
    IntegrationDetail,
    IntegrationList,
    IntegrationRow,
    MappingRow,
    PermissionRow,
    UseCaseRow,
)
from atlas.store.db import agent_engine

router = APIRouter()

MAX_ROWS = 500  # integrations in one page
MAX_MAPPINGS = 500  # field mappings shown for one integration
MAX_ALIASES = 12

# Counts and flags for each listed integration, from the other views.
ROW = """
SELECT b.integration_id, b.name, b.platform, b.version, b.layer, b.url, b.products,
       b.evidence_id, e.url AS evidence_url, e.source_id, e.path, e.line_start, e.line_end,
       (SELECT coalesce(array_agg(DISTINCT u.category) FILTER (WHERE u.category IS NOT NULL), '{}')
          FROM v_use_case u WHERE u.integration_id = b.integration_id) AS categories,
       (SELECT count(DISTINCT u.use_case_id) FROM v_use_case u
         WHERE u.integration_id = b.integration_id) AS use_cases,
       (SELECT count(DISTINCT p.endpoint_id) FROM v_endpoint p
         WHERE p.integration_id = b.integration_id) AS endpoints,
       (SELECT count(DISTINCT m.mapping_id) FROM v_field_mapping m
         WHERE m.integration_id = b.integration_id) AS mappings,
       (SELECT bool_or(p.has_retry) FROM v_endpoint p
         WHERE p.integration_id = b.integration_id) AS has_retry
FROM base b JOIN evidence e ON e.id = b.evidence_id
"""

# What a search matches: the integration's name, a product or one of its aliases, an API path.
# A union of ids: the same test written as ORed EXISTS clauses took seconds on the full index.
SEARCH = """i.integration_id IN (
  SELECT s.integration_id FROM v_integration s
   WHERE s.name ILIKE :like OR array_to_string(s.products, ' ') ILIKE :like
  UNION SELECT s.integration_id FROM v_integration s
   JOIN v_alias a ON a.product = ANY(s.products) WHERE a.alias ILIKE :like
  UNION SELECT p.integration_id FROM v_endpoint p WHERE p.path_template ILIKE :like)"""


def _row(r: Any) -> IntegrationRow:
    return IntegrationRow(
        integration_id=r.integration_id,
        name=r.name,
        platform=r.platform,
        version=r.version,
        layer=r.layer,
        url=r.url or r.evidence_url or local_link(r.source_id, r.path, r.line_start, r.line_end),
        products=list(r.products or []),
        categories=sorted(r.categories),
        use_cases=r.use_cases,
        endpoints=r.endpoints,
        mappings=r.mappings,
        has_retry=r.has_retry,
        evidence_id=r.evidence_id,
    )


def _like(q: str) -> str:
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@router.get("/integrations")
def integrations(
    q: str | None = Query(None, max_length=200, description="Name, product, alias or API path"),
    product: str | None = Query(None, description="Canonical product, as /coverage names it"),
    platform: str | None = None,
    source: str | None = Query(None, description="Source id, as GET /sources names it"),
    category: Category | None = None,
    limit: int = Query(100, ge=1, le=MAX_ROWS),
    offset: int = Query(0, ge=0),
) -> IntegrationList:
    """Indexed integrations, by product then platform, with what each implements."""
    where, values = ["true"], {"limit": limit, "offset": offset}
    if q and q.strip():
        where.append(SEARCH)
        values["like"] = _like(q.strip())
    if product:
        where.append(":product = ANY(i.products)")
        values["product"] = product
    if platform:
        where.append("i.platform = :platform")
        values["platform"] = platform
    if source:
        where.append("i.source_id = :source")
        values["source"] = source
    if category:
        where.append(
            "EXISTS (SELECT 1 FROM v_use_case u WHERE u.integration_id = i.integration_id "
            "AND u.category = :category)"
        )
        values["category"] = category
    sql = (
        "WITH base AS (SELECT * FROM v_integration i WHERE "
        + " AND ".join(where)
        + "), page AS (SELECT * FROM base "
        "ORDER BY lower(coalesce(products[1], name)), platform, lower(name), integration_id "
        "LIMIT :limit OFFSET :offset) "
        + ROW.replace("FROM base b", "FROM page b")
        + " ORDER BY lower(coalesce(b.products[1], b.name)), b.platform, lower(b.name), "
        "b.integration_id"
    )
    with agent_engine().connect() as c:
        total = c.execute(
            text("SELECT count(*) FROM v_integration i WHERE " + " AND ".join(where)), values
        ).scalar_one()
        rows = c.execute(text(sql), values).all()
    return IntegrationList(total=total, rows=[_row(r) for r in rows])


def _use_cases(c: Connection, integration_id: int) -> list[tuple[Any, int | None]]:
    rows = c.execute(
        text(
            "SELECT DISTINCT ON (use_case_id) use_case_id, name, raw_name, type, action, category, "
            "version_added, date_added, evidence_id FROM v_use_case WHERE integration_id = :id "
            "ORDER BY use_case_id"
        ),
        {"id": integration_id},
    ).all()
    return [
        (r, r.evidence_id)
        for r in sorted(rows, key=lambda r: (r.category or "~", r.name or r.raw_name))
    ]


@router.get("/integrations/{integration_id}")
def integration_detail(integration_id: int) -> IntegrationDetail:
    """Everything indexed about one integration, each fact with its evidence."""
    p = {"id": integration_id, "max": MAX_MAPPINGS}
    with agent_engine().connect() as c:
        found = c.execute(
            text(
                "WITH base AS (SELECT * FROM v_integration WHERE integration_id = :id) "
                + ROW.replace(
                    "SELECT b.integration_id,",
                    "SELECT b.source_id AS source, "
                    "b.publisher, b.field_evidence, b.integration_id,",
                )
            ),
            p,
        ).one_or_none()
        if found is None:
            raise HTTPException(404, f"No integration has id {integration_id}.")
        use_cases = _use_cases(c, integration_id)
        endpoints = c.execute(
            text(
                "SELECT DISTINCT ON (endpoint_id) endpoint_id, method, host, path_template, auth, "
                "pagination, rate_limit, use_cases, has_retry, backoff, handles_429, logs_errors, "
                "evidence_id, error_handling_evidence_id FROM v_endpoint "
                "WHERE integration_id = :id ORDER BY endpoint_id"
            ),
            p,
        ).all()
        mappings = c.execute(
            text(
                "SELECT DISTINCT ON (mapping_id) mapping_id, source_field, target_field, "
                "target_schema, transform, use_case, evidence_id FROM v_field_mapping "
                "WHERE integration_id = :id ORDER BY mapping_id LIMIT :max"
            ),
            p,
        ).all()
        permissions = c.execute(
            text(
                "SELECT DISTINCT ON (permission_id) permission_id, scope_or_role, use_case, "
                "evidence_id FROM v_permission WHERE integration_id = :id ORDER BY permission_id"
            ),
            p,
        ).all()
        aliases = (
            c.execute(
                text(
                    "SELECT DISTINCT alias FROM v_alias WHERE product = ANY(:products) "
                    "ORDER BY alias"
                ),
                {**p, "products": list(found.products or [])},
            )
            .scalars()
            .all()
        )
        version_id = (found.field_evidence or {}).get("version")
        handling = next((e for e in endpoints if e.error_handling_evidence_id is not None), None)
        ev = evidence_rows(
            c,
            [found.evidence_id, version_id]
            + [i for _, i in use_cases]
            + [e.evidence_id for e in endpoints]
            + [m.evidence_id for m in mappings]
            + [x.evidence_id for x in permissions]
            + ([handling.error_handling_evidence_id] if handling else []),
        )

    own = {p.lower() for p in found.products or []}

    def at(i: int | None):
        return ev.get(i) if i is not None else None

    return IntegrationDetail(
        integration=_row(found),
        source_id=found.source,
        publisher=found.publisher,
        aliases=[a for a in aliases if a not in own][:MAX_ALIASES],
        evidence=at(found.evidence_id),
        version_evidence=at(version_id),
        use_cases=[
            UseCaseRow(
                name=r.name,
                raw_name=r.raw_name,
                type=r.type,
                action=r.action,
                category=r.category,
                version_added=r.version_added,
                date_added=str(r.date_added) if r.date_added else None,
                evidence=at(i),
            )
            for r, i in use_cases
        ],
        endpoints=[
            EndpointRow(
                method=e.method,
                host=e.host,
                path_template=e.path_template,
                auth=e.auth,
                pagination=e.pagination,
                rate_limit=e.rate_limit,
                use_cases=list(e.use_cases or []),
                evidence=at(e.evidence_id),
            )
            for e in endpoints
        ],
        mappings=[
            MappingRow(
                source_field=m.source_field,
                target_field=m.target_field,
                target_schema=m.target_schema,
                transform=m.transform,
                use_case=m.use_case,
                evidence=at(m.evidence_id),
            )
            for m in mappings
        ],
        error_handling=ErrorHandling(
            has_retry=handling.has_retry,
            backoff=handling.backoff,
            handles_429=handling.handles_429,
            logs_errors=handling.logs_errors,
            evidence=at(handling.error_handling_evidence_id),
        )
        if handling
        else None,
        permissions=[
            PermissionRow(
                scope_or_role=x.scope_or_role, use_case=x.use_case, evidence=at(x.evidence_id)
            )
            for x in permissions
        ],
    )

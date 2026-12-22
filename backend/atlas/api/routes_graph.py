"""The index as a graph: GET /graph, every product and platform, and GET /graph/products/{name},
how one product's integrations connect it to platforms, APIs, capabilities and schemas."""

from collections import defaultdict

from fastapi import APIRouter, HTTPException
from sqlalchemy import text

from atlas.agent.tools import Names, NothingFound, index_size
from atlas.api.evidence import evidence_rows
from atlas.api.routes_data import platforms
from atlas.api.schemas import (
    Graph,
    GraphCapability,
    GraphLink,
    GraphPlatform,
    GraphProduct,
    ProductGraph,
    ProductGraphCapability,
    ProductGraphEndpoint,
    ProductGraphIntegration,
    ProductGraphSchema,
    ProductGraphScope,
)
from atlas.config.loader import get_config
from atlas.store.db import agent_engine

router = APIRouter()

LINKS = """
SELECT product, platform, count(*) AS integrations,
       count(*) FILTER (WHERE layer = 'deep') AS deep
FROM (SELECT unnest(products) AS product, platform, layer FROM v_integration) i
GROUP BY product, platform ORDER BY product, platform
"""
CAPABILITIES = """
SELECT product, platform, type, category, count(DISTINCT use_case_id) AS use_cases
FROM v_use_case WHERE product IS NOT NULL AND type IS NOT NULL
GROUP BY product, platform, type, category ORDER BY product, platform, type, category
"""
SCHEMAS = """
SELECT platform, coalesce(target_schema, 'unknown') AS schema,
       count(DISTINCT mapping_id) AS mappings
FROM v_field_mapping GROUP BY 1, 2 ORDER BY 1, 3 DESC
"""


@router.get("/graph")
def graph() -> Graph:
    """Every product linked to each platform it has integrations on, and what they do there."""
    with agent_engine().connect() as c:
        sizes = index_size(c)
        links = c.execute(text(LINKS)).all()
        capabilities = c.execute(text(CAPABILITIES)).all()
        schemas = c.execute(text(SCHEMAS)).all()
        focus = set(
            c.execute(text("SELECT DISTINCT product FROM v_alias WHERE is_focus")).scalars()
        )
    does: dict[tuple[str, str], list[GraphCapability]] = defaultdict(list)
    for r in capabilities:
        does[r.product, r.platform].append(
            GraphCapability(type=r.type, category=r.category, use_cases=r.use_cases)
        )
    products: dict[str, list[GraphLink]] = defaultdict(list)
    for r in links:
        products[r.product].append(
            GraphLink(
                platform=r.platform,
                integrations=r.integrations,
                deep=r.deep,
                capabilities=does[r.product, r.platform],
            )
        )
    lands: dict[str, dict[str, int]] = defaultdict(dict)
    for r in schemas:
        lands[r.platform][r.schema] = r.mappings
    return Graph(
        platforms=[
            GraphPlatform(
                platform=p, integrations=sizes.get(p, 0), indexed=p in sizes, schemas=lands[p]
            )
            for p in platforms()
        ],
        products=[
            GraphProduct(product=name, is_focus=name in focus, links=found)
            for name, found in products.items()
        ],
    )


@router.get("/graph/products/{name}")
def product_graph(name: str) -> ProductGraph:
    """Any spelling of the product. Every connection carries evidence to open its source."""
    with agent_engine().connect() as c:
        try:
            product, _ = Names(c, get_config()).need_product(name)
        except NothingFound as e:
            raise HTTPException(404, str(e)) from None
        integrations = c.execute(
            text(
                "SELECT integration_id, name, platform, version, layer, evidence_id, "
                "array_remove(products, :product) AS other_products FROM v_integration "
                "WHERE :product = ANY(products) ORDER BY platform, lower(name), integration_id"
            ),
            {"product": product},
        ).all()
        ids = {"ids": [r.integration_id for r in integrations], "product": product}
        endpoints = c.execute(
            text(
                "SELECT endpoint_id, integration_id, method, host, path_template, auth, "
                "evidence_id FROM v_endpoint WHERE integration_id = ANY(:ids) "
                "ORDER BY integration_id, path_template, method"
            ),
            ids,
        ).all()
        capabilities = c.execute(
            text(
                "SELECT integration_id, type, category, count(DISTINCT use_case_id) AS use_cases, "
                "array_agg(DISTINCT coalesce(name, raw_name)) AS names, "
                "min(evidence_id) AS evidence_id FROM v_use_case "
                "WHERE integration_id = ANY(:ids) AND product = :product AND type IS NOT NULL "
                "GROUP BY integration_id, type, category ORDER BY integration_id, type, category"
            ),
            ids,
        ).all()
        schemas = c.execute(
            text(
                "SELECT integration_id, coalesce(target_schema, 'unknown') AS schema, "
                "count(DISTINCT mapping_id) AS mappings, min(evidence_id) AS evidence_id "
                "FROM v_field_mapping WHERE product = :product AND integration_id = ANY(:ids) "
                "GROUP BY 1, 2 ORDER BY 1, 3 DESC"
            ),
            ids,
        ).all()
        scopes = c.execute(
            text(
                "SELECT DISTINCT integration_id, scope_or_role AS scope, evidence_id "
                "FROM v_permission WHERE product = :product AND integration_id = ANY(:ids) "
                "ORDER BY integration_id, scope"
            ),
            ids,
        ).all()
        indexed = sorted(index_size(c))
        evidence = evidence_rows(
            c,
            [
                r.evidence_id
                for rows in (integrations, endpoints, capabilities, schemas, scopes)
                for r in rows
            ],
        )
    return ProductGraph(
        product=product,
        platforms=platforms(),
        indexed=indexed,
        integrations=[ProductGraphIntegration(**r._mapping) for r in integrations],
        endpoints=[ProductGraphEndpoint(**r._mapping) for r in endpoints],
        capabilities=[ProductGraphCapability(**r._mapping) for r in capabilities],
        schemas=[ProductGraphSchema(**r._mapping) for r in schemas],
        scopes=[ProductGraphScope(**r._mapping) for r in scopes],
        evidence=evidence,
    )

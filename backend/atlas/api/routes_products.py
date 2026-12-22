"""GET /products/{name}: one product across every platform, for the product page."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import text

from atlas.agent.tools import Names, NothingFound, index_size
from atlas.api.evidence import evidence_rows
from atlas.api.routes_data import platforms
from atlas.api.schemas import EvidenceRow
from atlas.config.loader import get_config
from atlas.store.db import agent_engine

router = APIRouter()

MAX_ALIASES = 20


class ProductIntegration(BaseModel):
    integration_id: int
    platform: str
    name: str
    version: str | None
    layer: str
    evidence_id: int | None


class ProductUseCase(BaseModel):
    use_case_id: int
    integration_id: int
    platform: str
    name: str
    type: str
    action: str | None
    category: str | None
    version_added: str | None
    date_added: str | None  # ISO date
    date_source: str | None
    evidence_id: int | None
    date_evidence_id: int | None  # the changelog lines behind the date; None for a Git date


class ProductLicence(BaseModel):
    kind: str  # tier, feature or requirement
    name: str | None
    free_trial: str | None
    nfr: str | None
    licensed: str | None
    min_tier: str | None
    use_case_type: str | None
    access: str | None
    evidence_id: int | None
    action: str | None
    basis: str | None  # requirements: scope_match, doc_statement or unknown
    notes: str | None
    tier_kind: str | None  # of the tier, or of min_tier
    tier_rank: int | None


class ProductPriority(BaseModel):
    use_case_type: str
    action: str | None
    score: float
    tier: str
    components: dict  # C, M, L, D, weights, licence_basis


class ProductDetail(BaseModel):
    product: str
    vendor: str | None
    is_focus: bool
    aliases: list[str]
    platforms: list[str]  # every configured platform, also those without this product
    indexed: list[str]  # the platforms with anything indexed: elsewhere a gap is not known
    integrations: list[ProductIntegration]
    use_cases: list[ProductUseCase]
    licence: list[ProductLicence]
    priorities: list[ProductPriority]
    evidence: dict[int, EvidenceRow]  # every evidence id above, to open its source


@router.get("/products/{name}")
def product_detail(name: str) -> ProductDetail:
    """Any spelling or alias of the product; 404 when it is not in the index."""
    cfg = get_config()
    with agent_engine().connect() as c:
        try:
            product, _ = Names(c, cfg).need_product(name)
        except NothingFound as e:
            raise HTTPException(404, str(e)) from None
        p = {"product": product}
        # The agent reads views only; the vendor comes from products.yaml.
        is_focus = bool(
            c.execute(
                text("SELECT bool_or(is_focus) FROM v_alias WHERE product = :product"), p
            ).scalar()
        )
        aliases = list(
            c.execute(
                text(
                    "SELECT alias FROM v_alias WHERE product = :product "
                    "AND alias <> lower(:product) ORDER BY alias LIMIT :n"
                ),
                {**p, "n": MAX_ALIASES},
            ).scalars()
        )
        integrations = c.execute(
            text(
                "SELECT integration_id, platform, name, version, layer, evidence_id "
                "FROM v_integration WHERE :product = ANY(products) ORDER BY platform, name"
            ),
            p,
        ).all()
        use_cases = c.execute(
            text(
                "SELECT use_case_id, integration_id, platform, COALESCE(name, raw_name) AS name, "
                "type, action, category, version_added, date_added::text AS date_added, "
                "date_source, evidence_id, date_evidence_id FROM v_use_case "
                "WHERE product = :product ORDER BY type, action NULLS LAST, platform, use_case_id"
            ),
            p,
        ).all()
        licence = c.execute(
            text(
                "SELECT kind, name, free_trial, nfr, licensed, min_tier, use_case_type, access, "
                "evidence_id, action, basis, notes, tier_kind, tier_rank FROM v_licence "
                "WHERE product = :product ORDER BY kind, tier_rank NULLS LAST, name"
            ),
            p,
        ).all()
        priorities = c.execute(
            text(
                "SELECT use_case_type, action, score, tier, components FROM v_priority "
                "WHERE product = :product ORDER BY score DESC"
            ),
            p,
        ).all()
        indexed = [k for k, n in index_size(c).items() if n]
        evidence = evidence_rows(
            c,
            [r.evidence_id for rows in (integrations, use_cases, licence) for r in rows]
            + [u.date_evidence_id for u in use_cases],
        )
    return ProductDetail(
        product=product,
        vendor=next((f.vendor for f in cfg.products.focus if f.name == product), None),
        is_focus=is_focus,
        aliases=aliases,
        platforms=platforms(),
        indexed=indexed,
        integrations=[ProductIntegration(**r._mapping) for r in integrations],
        use_cases=[ProductUseCase(**r._mapping) for r in use_cases],
        licence=[ProductLicence(**r._mapping) for r in licence],
        priorities=[ProductPriority(**r._mapping) for r in priorities],
        evidence=evidence,
    )

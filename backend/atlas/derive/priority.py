"""Which use cases of a product to take to market first (plan.md section 6.9).

For each (product, type, action) in `use_case`:
- C, coverage: platforms with it / platforms with any integration of the product.
- M, maturity: per integration with it, 1 - rank(its version_added among the versions its
  use cases were added in) / max(1, n - 1), averaged. A use case without a version counts 0.5.
- L, licence access: `licence_access[access]` of the licence requirement for (product, type,
  action), else (product, type), else `unknown`; a scope match wins over a doc statement.
- D, depth: endpoints, mappings and use-case rows behind it / the product's largest.
S is the weighted sum. Sorted by S, ties by C: the first ceil(n * p1) are P1, up to
ceil(n * p2) are P2, the rest P3; n * p is rounded to 2 decimals first. Every product's
rows are replaced in one transaction.
"""

import json
import logging
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import Connection, text

from atlas.config.models import PriorityConfig

log = logging.getLogger(__name__)

UNKNOWN_VERSION = 0.5


@dataclass
class Fact:
    """One use-case row with what the score needs."""

    product_id: int
    integration_id: int
    platform: str
    type: str
    action: str  # "" when there is none, as in priority_score
    version: str | None
    endpoints: int = 0
    mappings: int = 0


@dataclass
class Score:
    product_id: int
    type: str
    action: str
    C: float
    M: float
    L: float
    D: float
    S: float = 0.0
    tier: str = ""
    basis: str = "unknown"
    weights: dict[str, float] = field(default_factory=dict)


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version))


def _maturity(facts: list[Fact], versions: dict[int, list[str]]) -> float:
    """Average over the integrations that have it; earliest version gives 1."""
    per: list[float] = []
    for iid in {f.integration_id for f in facts}:
        found = [f.version for f in facts if f.integration_id == iid and f.version]
        if not found:
            per.append(UNKNOWN_VERSION)
            continue
        ordered = versions[iid]
        first = min(found, key=_version_key)
        per.append(1 - ordered.index(first) / max(1, len(ordered) - 1))
    return sum(per) / len(per)


def score(
    facts: list[Fact], access: dict[tuple, tuple[str, str]], cfg: PriorityConfig
) -> list[Score]:
    """Scores for one product's use-case rows. `access` maps (type, action) and (type, "")
    to the licence requirement's (access, basis)."""
    w = cfg.weights
    platforms = {f.platform for f in facts}
    versions: dict[int, list[str]] = defaultdict(list)
    for f in facts:
        if f.version and f.version not in versions[f.integration_id]:
            versions[f.integration_id].append(f.version)
    for v in versions.values():
        v.sort(key=_version_key)

    groups: dict[tuple[str, str], list[Fact]] = defaultdict(list)
    for f in facts:
        groups[(f.type, f.action)].append(f)
    depth = {k: sum(1 + f.endpoints + f.mappings for f in g) for k, g in groups.items()}
    deepest = max(depth.values(), default=1)

    out = []
    for (kind, action), g in groups.items():
        found = access.get((kind, action)) or access.get((kind, ""))
        s = Score(
            product_id=g[0].product_id,
            type=kind,
            action=action,
            C=len({f.platform for f in g}) / len(platforms),
            M=_maturity(g, versions),
            L=cfg.licence_access.get(
                found[0] if found else "unknown", cfg.licence_access["unknown"]
            ),
            D=depth[(kind, action)] / deepest,
            basis=found[1] if found else "unknown",
            weights=dict(w),
        )
        s.S = w["coverage"] * s.C + w["maturity"] * s.M + w["licence"] * s.L + w["depth"] * s.D
        out.append(s)
    out.sort(key=lambda s: (-s.S, -s.C, s.type, s.action))
    n = len(out)
    # The fractions stand for thirds: 3 * 0.3334 is 1.0002, which must cut at 1, not 2.
    p1, p2 = (math.ceil(round(n * cfg.tiers[k], 2)) for k in ("p1_top_fraction", "p2_top_fraction"))
    for i, s in enumerate(out):
        s.tier = "P1" if i < p1 else "P2" if i < p2 else "P3"
    return out


FACTS = """
SELECT ip.product_id, u.integration_id, s.platform, u.type, COALESCE(u.action, '') AS action,
       u.version_added AS version,
       (SELECT count(*) FROM use_case_endpoint ue WHERE ue.use_case_id = u.id) AS endpoints,
       (SELECT count(*) FROM field_mapping m WHERE m.use_case_id = u.id) AS mappings
FROM use_case u
JOIN integration i ON i.id = u.integration_id AND i.status = 'ok'
JOIN source s ON s.id = i.source_id
JOIN integration_product ip ON ip.integration_id = i.id
"""


def derive(c: Connection, cfg: PriorityConfig) -> dict[str, int]:
    """Recompute every product's priorities. Returns counts by tier."""
    by_product: dict[int, list[Fact]] = defaultdict(list)
    for r in c.execute(text(FACTS)):
        by_product[r.product_id].append(Fact(**r._mapping))
    # A requirement the docs do not settle (basis unknown) counts as none; a scope match
    # wins over a statement in the docs.
    access: dict[int, dict[tuple, tuple[str, str]]] = defaultdict(dict)
    for r in c.execute(
        text(
            "SELECT product_id, use_case_type, action, access, basis FROM licence_requirement "
            "WHERE basis <> 'unknown' ORDER BY basis = 'scope_match'"
        )
    ):
        access[r.product_id][(r.use_case_type, r.action or "")] = (r.access, r.basis)

    rows = []
    for pid, facts in by_product.items():
        for s in score(facts, access[pid], cfg):
            components = {
                "C": round(s.C, 4),
                "M": round(s.M, 4),
                "L": round(s.L, 4),
                "D": round(s.D, 4),
                "weights": s.weights,
                "licence_basis": s.basis,
            }
            rows.append(
                {
                    "p": pid,
                    "t": s.type,
                    "a": s.action,
                    "s": round(s.S, 4),
                    "tier": s.tier,
                    "c": json.dumps(components),
                }
            )
    c.execute(text("DELETE FROM priority_score"))
    if rows:
        c.execute(
            text(
                "INSERT INTO priority_score (product_id, use_case_type, action, score, tier, "
                "components) VALUES (:p, :t, :a, :s, :tier, CAST(:c AS jsonb))"
            ),
            rows,
        )
    counts = {t: sum(r["tier"] == t for r in rows) for t in ("P1", "P2", "P3")}
    log.info("priorities for %d products: %s", len(by_product), counts)
    return counts

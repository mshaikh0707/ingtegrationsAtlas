"""Priority scores (plan.md section 6.9), on a hand-computed example."""

import pytest
from atlas.config.models import PriorityConfig
from atlas.derive.priority import Fact, score

CFG = PriorityConfig(
    weights={"coverage": 0.40, "maturity": 0.25, "licence": 0.20, "depth": 0.15},
    licence_access={"free_trial": 1.0, "base": 1.0, "licensed": 0.75, "unknown": 0.5},
    tiers={"p1_top_fraction": 0.3334, "p2_top_fraction": 0.6667},
)


def fact(iid, platform, kind, action="", version=None, endpoints=0, mappings=0):
    return Fact(1, iid, platform, kind, action, version, endpoints, mappings)


def test_three_use_cases_on_three_platforms():
    facts = [
        # logs: on all three platforms, first in every integration's history.
        fact(1, "A", "log_ingestion", version="1.0", mappings=3),
        fact(2, "B", "log_ingestion", version="2.0", mappings=2),
        fact(3, "C", "log_ingestion", version="1.0"),
        # isolate host: two platforms, the latest version on A, no version on C.
        fact(1, "A", "incident_response", "isolate_host", version="3.0", endpoints=1),
        fact(3, "C", "incident_response", "isolate_host"),
        # enrichment: one platform, the middle version of A.
        fact(1, "A", "alert_enrichment", version="2.0"),
    ]
    access = {
        ("incident_response", "isolate_host"): ("licensed", "scope_match"),
        ("alert_enrichment", ""): ("free_trial", "doc_statement"),
    }
    logs, isolate, enrich = score(facts, access, CFG)

    # logs: C = 3/3; M = (1 + 1 + 1) / 3 (B and C have one version each); L unknown;
    # D = (3 rows + 5 mappings) / 8.
    assert (logs.type, logs.C, logs.M, logs.L, logs.D) == ("log_ingestion", 1, 1, 0.5, 1)
    assert logs.S == pytest.approx(0.40 + 0.25 + 0.10 + 0.15)
    # isolate: C = 2/3; M = (0 for A's latest of 3 versions + 0.5 unknown) / 2; L licensed;
    # D = (2 rows + 1 endpoint) / 8.
    assert (isolate.C, isolate.M, isolate.L, isolate.D) == (pytest.approx(2 / 3), 0.25, 0.75, 3 / 8)
    assert isolate.S == pytest.approx(0.40 * 2 / 3 + 0.25 * 0.25 + 0.20 * 0.75 + 0.15 * 3 / 8)
    # enrich: C = 1/3; M = 1 - 1/2; L from the type-only requirement; D = 1/8.
    assert (enrich.C, enrich.M, enrich.L, enrich.D) == (pytest.approx(1 / 3), 0.5, 1.0, 1 / 8)
    assert (isolate.basis, enrich.basis, logs.basis) == ("scope_match", "doc_statement", "unknown")
    assert [s.tier for s in (logs, isolate, enrich)] == ["P1", "P2", "P3"]


def test_unknown_licence_counts_one_half():
    [s] = score([fact(1, "A", "log_ingestion")], {}, CFG)
    assert (s.L, s.M, s.tier) == (0.5, 0.5, "P1")

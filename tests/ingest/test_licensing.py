from atlas.config.models import DocUrl
from atlas.ingest import licensing, pipeline
from atlas.ingest.fetch.base import files_dir
from atlas.ingest.fetch.http_docs import snapshot_name
from atlas.llm.gateway import LLMResult, LLMUnavailable
from atlas.settings import get_settings
from sqlalchemy import text

URL = "https://example.com/pricing"
PAGE = """URL: https://example.com/pricing
FETCHED: 2026-12-20T10:00:00+00:00
PRODUCT: Okta
KIND: licence
---
Plans
Starter: for small teams.
Enterprise: for large organisations.
The okta.users.manage scope is included in the Enterprise plan.
System log export to a SIEM is available on every paid plan.
"""


def ev(line, quote):
    return {"path": snapshot_name(URL), "line_start": line, "line_end": line, "quote": quote}


ANSWER = {
    "tiers": [
        {
            "tier_name": "Starter",
            "kind": "base",
            "rank": 0,
            "ev": ev(7, "Starter: for small teams."),
        },
        {
            "tier_name": "Enterprise",
            "kind": "enterprise_only",
            "rank": 1,
            "ev": ev(8, "Enterprise: for large"),
        },
        # Not on the page: dropped.
        {"tier_name": "Platinum", "kind": "add_on", "rank": 2, "ev": ev(9, "Platinum costs extra")},
    ],
    "features": [
        {
            "feature": "okta.users.manage",
            "licensed": "yes",
            "min_tier": "Enterprise",
            "ev": ev(9, "The okta.users.manage scope is included in the Enterprise plan."),
        }
    ],
    "requirements": [
        {
            "use_case_type": "log_ingestion",
            "access": "base",
            "notes": "every paid plan",
            "ev": ev(10, "System log export to a SIEM is available on every paid plan."),
        },
        # Not one of the product's use cases: dropped.
        {"use_case_type": "threat_intel", "access": "base", "ev": ev(10, "System log export")},
    ],
}


def setup(seeded, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)
    root = files_dir("vendor_licensing", tmp_path)
    root.mkdir(parents=True)
    (root / snapshot_name(URL)).write_text(PAGE, encoding="utf-8", newline="\n")
    with seeded.writer_engine().begin() as c:
        c.execute(
            text(
                "INSERT INTO use_case (integration_id, raw_name, type, category, via, evidence_id) "
                "VALUES (1, 'events', 'alert_ingestion', 'SIEM', 'rule', 14);"
                "INSERT INTO permission (integration_id, use_case_id, scope_or_role, via) "
                "SELECT 6, id, 'okta.users.manage', 'rule' FROM use_case "
                "WHERE raw_name = 'disable user'"
            )
        )


def config(cfg):
    profiles = dict(cfg.profiles)
    profile = profiles["vendor_licensing"]
    return cfg.model_copy(
        update={"licensing": {"Okta": [DocUrl(url=URL, product="Okta", kind="licence")]}}
    ), profile


def rows(db, sql):
    with db.writer_engine().connect() as c:
        return [tuple(r) for r in c.execute(text(sql))]


def test_licence_pages_give_tiers_features_and_requirements_with_evidence(
    seeded, tmp_path, monkeypatch, cfg
):
    setup(seeded, tmp_path, monkeypatch)
    monkeypatch.setattr(
        licensing, "complete", lambda *a, **k: LLMResult(text=None, model="m", data=ANSWER)
    )
    cfg, profile = config(cfg)

    stats = pipeline.read_licences(cfg, profile)

    assert stats["licence_dropped_unverified"] == 1 and stats["licence_dropped_unlisted"] == 1
    assert rows(seeded, "SELECT tier_name, kind, rank FROM licence_tier ORDER BY rank") == [
        ("Starter", "base", 0),
        ("Enterprise", "enterprise_only", 1),
    ]
    assert rows(
        seeded,
        "SELECT name, licensed, min_tier FROM v_licence WHERE kind = 'feature'",
    ) == [("okta.users.manage", "yes", "Enterprise")]
    assert rows(
        seeded,
        "SELECT use_case_type, action, access, basis, min_tier FROM v_licence "
        "WHERE kind = 'requirement' ORDER BY use_case_type",
    ) == [
        ("alert_ingestion", None, "unknown", "unknown", None),
        ("incident_response", "disable_user", "enterprise_only", "scope_match", "Enterprise"),
        ("log_ingestion", None, "base", "doc_statement", None),
    ]
    # Every fact but the unknown one cites the page, at the quoted line, dated when saved.
    cited = rows(
        seeded,
        "SELECT e.source_id, e.path, e.line_start, e.commit_or_version, e.quote, e.url "
        "FROM v_licence l JOIN evidence e ON e.id = l.evidence_id "
        "WHERE l.use_case_type = 'log_ingestion'",
    )
    assert cited == [
        (
            "vendor_licensing",
            snapshot_name(URL),
            10,
            "2026-12-20",
            "System log export to a SIEM is available on every paid plan.",
            URL
            + "#:~:text="
            + "%20".join("System log export to a SIEM is available on every paid plan.".split()),
        )
    ]
    assert rows(
        seeded, "SELECT count(*) FROM v_licence WHERE basis <> 'unknown' AND evidence_id IS NULL"
    ) == [(0,)]


def test_a_model_without_an_answer_keeps_the_rows_and_a_product_without_pages_is_skipped(
    seeded, tmp_path, monkeypatch, cfg
):
    setup(seeded, tmp_path, monkeypatch)
    cfg, profile = config(cfg)
    monkeypatch.setattr(
        licensing, "complete", lambda *a, **k: LLMResult(text=None, model="m", data=ANSWER)
    )
    pipeline.read_licences(cfg, profile)
    before = rows(seeded, "SELECT kind, name, basis FROM v_licence ORDER BY 1, 2")

    def waiting(*a, **k):
        raise LLMUnavailable("request is in the outbox")

    monkeypatch.setattr(licensing, "complete", waiting)
    stats = pipeline.read_licences(cfg, profile)
    assert stats["licence_waiting"] == 1
    assert rows(seeded, "SELECT kind, name, basis FROM v_licence ORDER BY 1, 2") == before

    other = cfg.model_copy(
        update={"licensing": {"Cloudflare": [DocUrl(url="https://example.com/x")]}}
    )
    assert pipeline.read_licences(other, profile)["licence_no_pages"] == 1


def test_a_short_page_leaves_its_share_of_the_budget_to_longer_ones():
    from atlas.ingest.readers.base import ReadResult

    def page(n):
        lines = ["URL: x", "---", *(["x" * 92] * n)]
        rr = ReadResult(format="text", text="\n".join(lines), lines=lines)
        return licensing.Page(
            doc=DocUrl(url="https://e.com"), name="p", read=rr, body_from=3, fetched=""
        )

    assert licensing._shares([page(10), page(1000)], 10_000) == [1000, 9000]

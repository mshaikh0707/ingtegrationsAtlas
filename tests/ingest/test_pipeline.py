import shutil
from collections import Counter

import pytest
from atlas.ingest import pipeline
from atlas.ingest.fetch import FetchError
from atlas.llm.gateway import LLMUnavailable
from sqlalchemy import text

SOURCES = ["elastic", "sentinel", "datadog", "splunk_soar"]


@pytest.fixture
def ready(test_db, fetched, monkeypatch):
    """Fixture files in place of downloads; returns them by source for editing."""
    files = {s: fetched(s) for s in SOURCES}
    monkeypatch.setattr(pipeline, "fetch", lambda profile, data_dir, only=None: files[profile.id])
    return files


def counts(summary):
    keys = ("new", "changed", "skipped", "failed", "removed")
    return {k: v for k, v in summary.counts.items() if k in keys and v}


def rows(db, sql):
    with db.writer_engine().connect() as c:
        return [tuple(r) for r in c.execute(text(sql))]


def test_ingest_then_skip(ready, test_db):
    assert counts(pipeline.ingest(SOURCES)) == {"new": 12}
    [(quote,)] = rows(
        test_db,
        "SELECT e.quote FROM integration i JOIN evidence e "
        "ON e.id = (i.field_evidence->>'version')::bigint WHERE i.unit_key = 'packages/okta'",
    )
    assert quote.startswith("version:")
    assert rows(test_db, "SELECT count(*) FROM integration WHERE evidence_id IS NULL") == [(0,)]
    assert rows(test_db, "SELECT count(*) FROM use_case")[0][0] > 50
    [(url,)] = rows(
        test_db,
        "SELECT e.url FROM integration i JOIN evidence e ON e.id = i.evidence_id "
        "WHERE i.unit_key = 'Solutions/Okta Single Sign-On'",
    )
    assert url.startswith("https://example.com/sentinel/blob/c1/Solutions/Okta%20Single%20Sign-On/")
    schemas = rows(
        test_db,
        "SELECT source_field, target_field, target_schema, use_case FROM v_field_mapping "
        "WHERE product = 'Okta' AND source_field IN ('okta.actor.id', 'json.actor.id', 'userId') "
        "ORDER BY 1, 2",
    )
    assert schemas == [
        ("json.actor.id", "okta.actor.id", "custom", "system"),
        ("okta.actor.id", "client.user.id", "ECS", "system"),
        ("okta.actor.id", "source.user.id", "ECS", "system"),
        ("okta.actor.id", "user.id", "ECS", "system"),
        ("userId", "ActorUserId", "ASIM", None),
    ]
    platforms = rows(
        test_db,
        "SELECT count(DISTINCT i.source_id) FROM integration i JOIN integration_product ip "
        "ON ip.integration_id = i.id JOIN product p ON p.id = ip.product_id "
        "WHERE p.canonical_name = 'Okta'",
    )
    assert platforms == [(3,)]

    before = rows(test_db, "SELECT count(*), max(id) FROM evidence")
    assert counts(pipeline.ingest(SOURCES)) == {"skipped": 12}
    assert rows(test_db, "SELECT count(*), max(id) FROM evidence") == before


def test_one_edit_changes_one_integration(ready, test_db):
    pipeline.ingest(["elastic"])
    before = rows(test_db, "SELECT count(*) FROM evidence")
    unit = ready["elastic"].roots[0].root_dir / "packages" / "okta"
    manifest = unit / "manifest.yml"
    manifest.write_text(manifest.read_text("utf-8") + "\n# edited\n", "utf-8")
    assert counts(pipeline.ingest(["elastic"])) == {"changed": 1, "skipped": 2}
    assert rows(test_db, "SELECT count(*) FROM evidence") == before  # old rows are replaced


def test_a_broken_unit_does_not_stop_the_rest(ready, test_db, monkeypatch):
    real = pipeline.extract

    def extract(profile, unit):
        if unit.unit_key.endswith("okta"):
            raise RuntimeError("boom")
        return real(profile, unit)

    monkeypatch.setattr(pipeline, "extract", extract)
    assert counts(pipeline.ingest(["elastic"])) == {"new": 2, "failed": 1}
    assert rows(test_db, "SELECT unit_key, error FROM integration WHERE status = 'failed'") == [
        ("packages/okta", "RuntimeError: boom")
    ]
    monkeypatch.setattr(pipeline, "extract", real)
    assert counts(pipeline.ingest(["elastic"])) == {"changed": 1, "skipped": 2}


def test_removed_unit_is_marked_and_can_return(ready, test_db, tmp_path):
    pipeline.ingest(["elastic"])
    unit = ready["elastic"].roots[0].root_dir / "packages" / "okta"
    shutil.move(unit, tmp_path / "aside")
    assert counts(pipeline.ingest(["elastic"])) == {"skipped": 2, "removed": 1}
    assert counts(pipeline.ingest(["elastic"])) == {"skipped": 2}
    shutil.move(tmp_path / "aside", unit)
    assert counts(pipeline.ingest(["elastic"])) == {"changed": 1, "skipped": 2}


def test_a_repo_that_failed_to_download_is_not_removed(ready):
    pipeline.ingest(["splunk_soar"])
    gone = ready["splunk_soar"].roots.pop(0)
    ready["splunk_soar"].failures[gone.prefix.rstrip("/")] = "timeout"
    assert counts(pipeline.ingest(["splunk_soar"])) == {"skipped": 2}


def test_one_source_failing_leaves_the_others(ready, monkeypatch):
    def fetch(profile, data_dir, only=None):
        if profile.id == "elastic":
            raise FetchError("offline")
        return ready[profile.id]

    monkeypatch.setattr(pipeline, "fetch", fetch)
    summary = pipeline.ingest(["elastic", "datadog"])
    assert summary.sources["elastic"] == {"error": "FetchError: offline"}
    assert counts(summary) == {"new": 3}


def test_unknown_source_is_refused():
    with pytest.raises(ValueError, match="unknown source: nope"):
        pipeline.ingest(["nope"])


def choose(db, unit_key, source="splunk_soar"):
    with db.writer_engine().begin() as c:
        c.execute(
            text("INSERT INTO deep_selection (source_id, unit_key) VALUES (:s, :u)"),
            {"s": source, "u": unit_key},
        )


def test_only_chosen_units_are_read_in_depth(ready, test_db, monkeypatch):
    read = []

    def deep(cfg, profile, unit, rec, role):
        read.append(unit.unit_key)
        return Counter(llm_endpoints=2)

    monkeypatch.setattr(pipeline, "deep_extract", deep)
    pipeline.ingest(["splunk_soar"])
    assert read == [] and rows(test_db, "SELECT DISTINCT layer FROM integration") == [("catalog",)]

    choose(test_db, "okta")
    summary = pipeline.ingest(["splunk_soar"], selected_only=True)
    assert read == ["okta"] and counts(summary) == {"changed": 1}
    assert summary.counts["deep"] == 1 and summary.counts["llm_endpoints"] == 2
    assert rows(test_db, "SELECT unit_key, layer FROM integration WHERE layer = 'deep'") == [
        ("okta", "deep")
    ]
    [(parsed, error, added)] = rows(
        test_db, "SELECT parsed_at IS NOT NULL, last_error, last_counts FROM deep_selection"
    )
    assert (parsed, error, added) == (True, None, {"llm_endpoints": 2})
    assert counts(pipeline.ingest(["splunk_soar"])) == {"skipped": 3}  # read once per model


def test_a_model_without_an_answer_keeps_the_catalog_record(ready, test_db, monkeypatch):
    def unavailable(cfg, profile, unit, rec, role):
        raise LLMUnavailable("Waiting for an answer from session/x")

    pipeline.ingest(["splunk_soar"])
    choose(test_db, "okta")
    monkeypatch.setattr(pipeline, "deep_extract", unavailable)
    summary = pipeline.ingest(["splunk_soar"], selected_only=True)
    assert counts(summary) == {"changed": 1} and summary.counts["deep_unavailable"] == 1
    assert rows(test_db, "SELECT DISTINCT layer FROM integration") == [("catalog",)]
    assert rows(test_db, "SELECT parsed_at, last_error FROM deep_selection") == [
        (None, "Waiting for an answer from session/x")
    ]
    # Tried again on the next run, and read in depth once the answer is there.
    monkeypatch.setattr(pipeline, "deep_extract", lambda *a: Counter())
    assert counts(pipeline.ingest(["splunk_soar"], selected_only=True)) == {"changed": 1}
    assert rows(test_db, "SELECT layer FROM integration WHERE unit_key = 'okta'") == [("deep",)]
    assert rows(test_db, "SELECT last_error FROM deep_selection") == [(None,)]


def test_a_selected_ingest_without_a_selection_reads_nothing(ready, test_db):
    summary = pipeline.ingest(SOURCES, selected_only=True)
    assert summary.sources == {} and rows(test_db, "SELECT count(*) FROM integration") == [(0,)]


def test_a_limit_keeps_what_is_indexed_and_prefers_focus_products(ready, test_db):
    stored = "SELECT unit_key FROM integration WHERE status = 'ok' ORDER BY 1"
    pipeline.ingest(units=["elastic:packages/okta"])
    # The same limit again reads the same integration, not the first folder.
    assert counts(pipeline.ingest(["elastic"], limit=1)) == {"skipped": 1}
    assert rows(test_db, stored) == [("packages/okta",)]
    # A higher one adds to it, and a lower one removes nothing.
    assert counts(pipeline.ingest(["elastic"], limit=2)) == {"new": 1, "skipped": 1}
    assert counts(pipeline.ingest(["elastic"], limit=1)) == {"skipped": 1}
    assert len(rows(test_db, stored)) == 2

    # From nothing: focus products before the rest, and what was chosen for a deep read before both.
    cfg = pipeline.get_config()
    units = pipeline.discover(cfg.profiles["datadog"], ready["datadog"])

    def order():
        with test_db.writer_engine().connect() as c:
            first = pipeline._first(c, cfg.products, units, 2)
        return [u.name_guess for u in first]

    assert order() == ["jamf_pro", "tenable"]
    pipeline.ingest(units=["datadog:none"])  # stores the source, which a choice refers to
    [other] = [u.unit_key for u in units if u.name_guess == "palo_alto_panorama"]
    choose(test_db, other, "datadog")
    assert order() == ["palo_alto_panorama", "jamf_pro"]


def test_named_units_are_the_only_ones_read(ready, test_db, monkeypatch):
    read = []
    monkeypatch.setattr(
        pipeline,
        "deep_extract",
        lambda cfg, profile, unit, rec, role: read.append(unit.unit_key) or Counter(),
    )
    summary = pipeline.ingest(units=["elastic:packages/okta", "splunk_soar:okta", "elastic:nope"])
    assert set(summary.sources) == {"elastic", "splunk_soar"}
    assert summary.counts["new"] == 2 and summary.counts["not_found"] == 1
    assert rows(test_db, "SELECT source_id, unit_key FROM integration ORDER BY 1") == [
        ("elastic", "packages/okta"),
        ("splunk_soar", "okta"),
    ]
    assert read == [] and rows(test_db, "SELECT count(*) FROM deep_selection") == [(0,)]

    # With deep, they are chosen for a deep read first, then read in depth.
    pipeline.ingest(units=["splunk_soar:okta"], deep=True)
    assert read == ["okta"]
    assert rows(test_db, "SELECT source_id, unit_key FROM deep_selection") == [
        ("splunk_soar", "okta")
    ]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"units": ["okta"]}, "not SOURCE:KEY"),
        ({"units": ["nosuch:okta"]}, "unknown source"),
        ({"units": ["elastic:packages/okta"], "limit": 3}, "cannot be combined"),
        ({"units": ["elastic:packages/okta"], "selected_only": True}, "cannot be combined"),
        ({"units": ["elastic:packages/okta"], "source_ids": ["sentinel"]}, "not in --source"),
        ({"deep": True}, "needs the integrations named"),
    ],
)
def test_bad_units_are_refused(kwargs, message):
    with pytest.raises(ValueError, match=message):
        pipeline.ingest(**kwargs)


@pytest.mark.network
def test_real_sources(test_db):
    summary = pipeline.ingest()
    assert not summary.counts.get("failed_sources")
    assert summary.counts["new"] > 2000
    assert summary.counts["failed"] == 0


def test_use_cases_are_dated_and_priorities_follow(ready, test_db):
    pipeline.ingest(SOURCES)
    dated = rows(
        test_db,
        "SELECT u.date_source, u.version_added IS NOT NULL, e.path FROM use_case u "
        "JOIN integration i ON i.id = u.integration_id "
        "LEFT JOIN evidence e ON e.id = u.date_evidence_id WHERE i.unit_key = 'packages/okta'",
    )
    # The fixtures have no Git history, so each date comes from the changelog.
    assert dated and {d[0] for d in dated} <= {"changelog", "inferred"}
    assert all(has_version and path.endswith("changelog.yml") for _, has_version, path in dated)
    soar = rows(
        test_db,
        "SELECT DISTINCT e.path FROM use_case u JOIN evidence e ON e.id = u.date_evidence_id "
        "JOIN integration i ON i.id = u.integration_id WHERE i.unit_key = 'crowdstrikeoauth'",
    )
    assert soar and all("/release_notes/" in p for (p,) in soar)
    tiers = rows(test_db, "SELECT DISTINCT tier FROM v_priority WHERE product = 'Okta'")
    assert {"P1"} <= {t for (t,) in tiers}

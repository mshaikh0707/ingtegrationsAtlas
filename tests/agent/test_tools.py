import json
from collections import Counter

import pytest
from atlas import trace
from atlas.agent.tools import TOOL_SCHEMAS, TOOLS, Names, run_tool
from atlas.config.loader import get_config
from atlas.store.db import agent_engine
from sqlalchemy import text

pytestmark = pytest.mark.db


@pytest.fixture(autouse=True)
def in_a_run(seeded):
    with trace.run("ask") as run:
        yield run


def find(**args):
    result = run_tool("find_integrations", args)
    assert result.error is None
    return result


def test_every_row_has_evidence_ids(prioritised, licensed):
    calls = [
        ("resolve", {"text": "okta"}),
        ("find_integrations", {"product": "okta"}),
        ("find_integrations", {"category": "SIEM", "group_by": "product"}),
        ("find_integrations", {"category": "SIEM", "group_by": "platform"}),
        ("get_integration", {"integration_id": 1}),
        ("compare_mappings", {"product": "okta"}),
        ("coverage", {}),
        ("priorities", {"product": "okta"}),
        ("licensing", {"product": "okta"}),
        ("chronology", {"product": "okta"}),
        ("read_source", {"evidence_id": 14}),
        ("sql", {"query": "SELECT name, evidence_id FROM v_integration"}),
    ]
    assert {name for name, _ in calls} == set(TOOLS)
    for name, args in calls:
        result = run_tool(name, args)
        assert result.rows and result.query_id and not result.error
        assert all(isinstance(r["evidence_ids"], list) for r in result.rows)
        if name != "resolve":
            # An unknown licence requirement has no source line; the query id is cited for it.
            cited = [r for r in result.rows if r.get("basis") != "unknown"]
            assert all(r["evidence_ids"] for r in cited)


def test_count_by_product_in_any_spelling():
    result = find(product="OKTA")
    assert result.total == 3
    assert result.counts == {"Elastic": 1, "Microsoft Sentinel": 1, "Splunk SOAR": 1}
    assert result.rows[0]["evidence_ids"] == [10, 11]  # the name's line and the version's line
    assert "Okta Verify" in result.note
    assert find(product="Falcon").total == find(product="CrowdStrike").total == 3


@pytest.mark.parametrize(
    ("args", "ids"),
    [
        ({"platform": "sentinel"}, {4, 5}),
        ({"action": "isolate host"}, {5, 7}),
        ({"action": "isolate_host", "platform": "soar"}, {7}),
        ({"use_case_type": "log ingestion", "product": "okta"}, {1, 4}),
        ({"category": "SOAR", "product": "okta"}, {6}),
        ({"path_contains": "/API/v1"}, {1}),
        ({"auth": "api_key"}, {1}),
        ({"has_retry": True}, {7}),
        ({"target_schema": "ecs"}, {1, 2}),
        ({"target_schema": "ASIM"}, {4, 5}),
        ({"layer": "deep"}, {5, 7}),
        ({"product": "SOAR"}, {5, 6, 7}),  # a category given as a product
        ({"product": "okta", "platform": "all"}, {1, 4, 6}),  # "all" means no filter
    ],
)
def test_filters(args, ids):
    assert {r["integration_id"] for r in find(**args).rows} == ids


def test_matching_use_cases_are_shown_with_their_evidence():
    [row] = find(action="isolate_host", platform="Splunk SOAR").rows
    assert row["use_cases"] == ["quarantine device"]
    assert row["evidence_ids"] == [31, 33]


def test_unknown_retry_is_reported():
    result = find(has_retry=False)
    assert [r["integration_id"] for r in result.rows] == [1]
    assert "unknown whether they retry" in result.note


def test_no_filter_lists_nothing():
    result = find()
    assert result.rows == [] and result.total == 7


def test_empty_results_say_what_was_searched():
    assert "Searched 2 Microsoft Sentinel" in find(product="Cloudflare", platform="Sentinel").note
    assert "No Splunk integrations have been indexed yet" in find(platform="Splunk").note
    missing = find(product="Oktaa")
    assert missing.total == 0 and "Similar names: Okta" in missing.note


def test_wrong_requests_are_explained():
    for name, args, message in [
        ("nope", {}, "no tool named"),
        ("find_integrations", {"platform": "moon"}, "is not a platform"),
        ("find_integrations", {"use_case_type": "x"}, "Types: log_ingestion"),
        ("find_integrations", {"colour": "x"}, "colour: Extra inputs"),
        ("get_integration", {"integration_id": 99}, "No integration has id 99"),
    ]:
        assert message in run_tool(name, args).error


def test_names_given_as_the_wrong_argument_are_moved():
    right = find(product="Okta")
    moved = find(platform="Okta")
    assert right.total and [r["evidence_ids"] for r in moved.rows] == [
        r["evidence_ids"] for r in right.rows
    ]
    assert "Read platform 'Okta' as product 'Okta'." in moved.note
    # "add" is no action, so the action given as a type takes its place.
    both = find(use_case_type="isolate_host", action="add")
    assert both.error is None and both.total == find(action="isolate_host").total
    assert "Ignored action 'add'" in both.note
    # Another product is already asked for, so nothing is moved and the mistake is explained.
    assert (
        "is not a platform"
        in run_tool("find_integrations", {"platform": "Okta", "product": "Cloudflare"}).error
    )


def test_values_that_say_nothing_new_are_dropped():
    # The product given twice, and an argument's own name given as a value.
    result = run_tool(
        "chronology", {"product": "Okta", "platform": "Okta", "action": "added_after"}
    )
    plain = run_tool("chronology", {"product": "Okta"})
    assert result.error is None and result.rows == plain.rows
    assert "Ignored platform 'Okta', which is the product." in result.note
    assert "Ignored action 'added_after', which is not one." in result.note
    column = run_tool("chronology", {"product": "Okta", "action": "version_added"})
    assert column.error is None and column.rows == plain.rows
    # A value moved into a slot is kept when the one it replaced is an argument's name.
    both = find(use_case_type="isolate_host", action="added_after")
    assert both.error is None and both.total == find(action="isolate_host").total
    # Any other wrong value is still explained, not dropped.
    assert "is not a known action" in run_tool("chronology", {"action": "explode"}).error


def test_priorities_take_an_action_wherever_it_is_given(test_db):
    with test_db.writer_engine().begin() as c:
        c.execute(
            text(
                "INSERT INTO priority_score (product_id, use_case_type, action, score, tier, "
                "components) VALUES (2, 'incident_response', 'isolate_host', 0.5, 'P2', '{}'), "
                "(2, 'alert_ingestion', '', 0.9, 'P1', '{}')"
            )
        )
    right = run_tool("priorities", {"product": "CrowdStrike", "action": "isolate_host"})
    assert [r["tier"] for r in right.rows] == ["P2"]
    moved = run_tool("priorities", {"product": "CrowdStrike", "use_case_type": "isolate_host"})
    assert moved.rows == right.rows
    tier = run_tool("priorities", {"product": "CrowdStrike", "action": "p1"})
    assert [r["use_case_type"] for r in tier.rows] == ["alert_ingestion"]
    as_gap = run_tool("priorities", {"product": "CrowdStrike", "missing_on": "alert_ingestion"})
    assert as_gap.error is None and [r["tier"] for r in as_gap.rows] == ["P1"]
    gap = run_tool("priorities", {"product": "CrowdStrike", "missing_on": "Splunk SOAR"})
    assert [r["use_case_type"] for r in gap.rows] == ["alert_ingestion"]


def test_compare_mappings_takes_one_platform():
    one = run_tool("compare_mappings", {"product": "Okta", "platform": "Elastic"})
    assert one.error is None
    assert (
        one.rows == run_tool("compare_mappings", {"product": "Okta", "platforms": ["Elastic"]}).rows
    )


def test_get_integration_lists_parts_and_limits_them():
    result = run_tool("get_integration", {"integration_id": 1})
    assert result.counts == {"use_case": 1, "api_call": 1, "field_mapping": 15, "permission": 0}
    assert result.truncated and len(result.rows) == 1 + 1 + 1 + 10
    assert "permission" in result.note


def test_get_integration_lists_every_use_case_of_a_large_integration(test_db):
    with test_db.writer_engine().begin() as c:
        c.execute(
            text(
                "INSERT INTO use_case (integration_id, raw_name, type, category, via, evidence_id) "
                "SELECT 6, 'action ' || n, 'other', 'SOAR', 'rule', 32 "
                "FROM generate_series(1, 55) n"
            )
        )
    result = run_tool("get_integration", {"integration_id": 6})
    assert sum(r["kind"] == "use_case" for r in result.rows) == result.counts["use_case"] == 56
    assert not result.truncated


def compare(**args):
    result = run_tool("compare_mappings", args)
    assert result.error is None
    return result


def test_each_platform_is_followed_to_its_last_name():
    result = compare(product="okta", source_field="actor.id")
    got = {(r["platform"], r["source_field"], r["target_field"], r.get("via")) for r in result.rows}
    assert got == {
        ("Elastic", "json.actor.id", "user.id", "okta.actor.id"),
        ("Microsoft Sentinel", "actor.id", "ActorUserId", "userId"),
        # Only custom names after it: the last one, with the name in between.
        ("Microsoft Sentinel", "actor.id", "actor_id_s", "OriginalUserId"),
    }
    elastic = next(r for r in result.rows if r["platform"] == "Elastic")
    assert elastic["field"] == "actor.id"  # without what the platform adds
    assert (elastic["evidence_ids"], elastic["target_schema"]) == ([50, 51], "ECS")
    assert result.rows[1]["target_schema"] == "ASIM"  # standard names before custom ones
    assert result.counts == {"Elastic": 14, "Microsoft Sentinel": 3}
    assert result.total == 1 and not result.truncated
    assert "No Datadog or Splunk integrations have been indexed yet." in result.note
    assert "The Okta integrations on Splunk SOAR have no field mappings" in result.note


def test_a_field_can_be_named_as_the_platform_calls_it():
    by_target = compare(product="Okta", source_field="ActorUserId", platforms=["Sentinel"])
    assert {r["target_field"] for r in by_target.rows} == {"ActorUserId", "actor_id_s"}
    missing = run_tool("compare_mappings", {"product": "okta", "source_field": "nothing.here"})
    assert missing.total == 0 and "Similar fields:" in missing.note
    partly = compare(product="okta", source_field="ipaddr")
    assert {r["target_field"] for r in partly.rows} == {"source.ip", "SrcIpAddr"}
    assert "named exactly 'ipaddr'" in partly.note


def test_fields_on_several_platforms_come_first():
    result = compare(product="Okta", platforms="Elastic, sentinel, all")
    assert result.counts == {
        "Elastic": 14,
        "Microsoft Sentinel": 3,
        "fields mapped on several platforms": 3,
    }
    fields = ["actor.id"] * 3 + ["client.ipAddress"] * 2 + ["src_a"] * 2
    assert [r["field"] for r in result.rows] == fields
    assert result.total == 3 and "Splunk" not in result.note  # only the platforms asked for
    turns = compare(product="falcon")  # no field on both platforms: each platform in turn
    assert [r["platform"] for r in turns.rows] == ["Elastic", "Microsoft Sentinel", "Elastic"]


def test_a_product_without_mappings_says_why():
    result = compare(product="Cloudflare")
    assert result.rows == [] and result.total == 0
    assert "The Cloudflare integrations on Elastic have no field mappings" in result.note
    assert "None of the indexed Microsoft Sentinel (2) or Splunk SOAR (2)" in result.note


def test_field_names_lose_what_the_platform_adds():
    with agent_engine().connect() as c:
        names = Names(c, get_config())
    assert names.field("json.actor.id", "Elastic") == "actor.id"
    assert names.field("my_app.audit.actor", "Elastic", ("My App", "audit")) == "actor"
    assert names.field("my_app.actor", None, ("My App", "audit")) == "actor"
    assert names.field("audit.actor", None, ("My App", "audit")) == "audit.actor"
    assert names.field("my_app", None, ("My App",)) == "my_app"


def test_coverage():
    result = run_tool("coverage", {"have": "SIEM", "missing": "SOAR"})
    assert [r["product"] for r in result.rows] == ["Cloudflare"]
    assert result.rows[0]["SIEM"] == ["Elastic"]
    assert run_tool("coverage", {"product": "okta"}).rows[0]["SOAR"] == ["Splunk SOAR"]


def test_names_in_a_question():
    with agent_engine().connect() as c:
        names = Names(c, get_config())
    found = names.mentioned("Can Splunk SOAR isolate a host with CrowdStrike or okta?")
    assert found == {
        "platform": ["Splunk SOAR"],
        "product": ["CrowdStrike Falcon", "Okta"],
        "action": ["isolate_host"],
    }
    assert names.mentioned("Which products have SIEM but no SOAR?") == {
        "category": ["SIEM", "SOAR"]
    }
    assert names.mentioned("Hello there") == {}
    found = names.mentioned("How does Splunk map Okta's actor.id compared with Sentinel, e.g.?")
    assert found == {
        "platform": ["Microsoft Sentinel", "Splunk"],
        "product": ["Okta"],
        "source_field": ["actor.id"],
    }
    assert "source_field" not in names.mentioned("Which apps can isolate_host?")


def test_results_fit_the_model(seeded):
    result = find(category="SIEM")
    assert '"evidence_ids":["E13"' in result.for_model(10_000)
    short = json.loads(result.for_model(500))
    assert short["truncated"] and len(short["rows"]) < 4 and short["total"] == 4


def test_calls_are_traced(seeded, in_a_run):
    assert find(product="okta").query_id == "Q1"
    run_tool("nope", {})
    with seeded.writer_engine().connect() as c:
        rows = c.execute(text("SELECT seq, tool, row_count, error FROM tool_call ORDER BY seq"))
        assert [tuple(r) for r in rows] == [
            (1, "find_integrations", 3, None),
            (2, "nope", 0, "There is no tool named 'nope'."),
        ]


def test_schemas_are_plain():
    assert len(TOOL_SCHEMAS) == len(TOOLS)
    assert "anyOf" not in json.dumps(TOOL_SCHEMAS)


# --- priorities and licensing ---------------------------------------------------------------


def write(seeded, sql):
    with seeded.writer_engine().begin() as c:
        c.execute(text(sql))


@pytest.fixture
def prioritised(seeded):
    from atlas.derive import priority

    with seeded.writer_engine().begin() as c:
        priority.derive(c, get_config().priority)
    return seeded


def test_priorities_carry_the_score_parts_platforms_and_use_case_evidence(prioritised):
    result = run_tool("priorities", {"product": "okta"})
    assert result.error is None and result.total == 2
    by_type = {r["use_case_type"]: r for r in result.rows}
    logs = by_type["log_ingestion"]
    assert logs["platforms"] == ["Elastic", "Microsoft Sentinel"]
    assert logs["evidence_ids"] == [14, 22]
    assert {"coverage", "maturity", "licence", "depth", "score", "tier"} <= logs.keys()
    assert by_type["incident_response"]["action"] == "disable_user"
    assert sum(result.counts.values()) == 2 and "Weights" in result.note
    assert [r["score"] for r in result.rows] == sorted(
        (r["score"] for r in result.rows), reverse=True
    )


def test_priorities_by_platform_and_what_a_platform_lacks(prioritised):
    lacking = run_tool("priorities", {"product": "crowdstrike", "missing_on": "splunk soar"})
    assert [(r["use_case_type"], r["platforms"]) for r in lacking.rows] == [
        ("alert_ingestion", ["Elastic"])
    ]
    having = run_tool("priorities", {"platform": "Microsoft Sentinel"})
    assert having.rows and all("Microsoft Sentinel" in r["platforms"] for r in having.rows)
    typed = run_tool("priorities", {"use_case_type": "incident response"})
    assert {r["product"] for r in typed.rows} == {"Okta", "CrowdStrike Falcon"}


def test_priorities_refuse_unknown_names(prioritised):
    assert "not a use-case type" in run_tool("priorities", {"use_case_type": "dancing"}).error
    assert "No product named" in run_tool("priorities", {"product": "nosuch"}).note
    empty = run_tool("priorities", {"product": "okta", "tier": "P3", "missing_on": "Elastic"})
    assert empty.total == 0 and empty.note.startswith("No priorities match")
    absent = run_tool("priorities", {"product": "cloudflare", "platform": "splunk soar"})
    assert "call priorities with missing_on" in absent.note


@pytest.fixture
def licensed(seeded):
    write(
        seeded,
        """
        INSERT INTO licence_tier (id, product_id, tier_name, kind, rank, evidence_id) VALUES
          (1, 1, 'Free', 'free_trial', 0, 10), (2, 1, 'Enterprise', 'licensed', 1, 11);
        INSERT INTO licence_feature (product_id, feature, free_trial, licensed, min_tier_id,
                                     evidence_id)
          VALUES (1, 'System Log API', 'no', 'yes', 2, 12);
        INSERT INTO licence_requirement (product_id, use_case_type, action, tier_id, access, basis,
                                         evidence_id)
          VALUES (1, 'log_ingestion', NULL, 2, 'licensed', 'doc_statement', 13),
                 (1, 'incident_response', 'disable_user', NULL, 'unknown', 'unknown', NULL);
        INSERT INTO permission (integration_id, use_case_id, scope_or_role, via, evidence_id)
          SELECT 6, id, 'okta.users.manage', 'rule', 35 FROM use_case
          WHERE raw_name = 'disable user';
        INSERT INTO licence_note (integration_id, statement, tier, access, via, evidence_id)
          VALUES (1, 'Requires an Enterprise licence.', 'Enterprise', 'licensed', 'rule', 19);
        """,
    )
    return seeded


def test_licensing_gives_every_kind_of_licence_fact_with_evidence(licensed):
    result = run_tool("licensing", {"product": "Okta"})
    assert result.error is None
    assert result.counts == {
        "requirement": 2,
        "tier": 2,
        "feature": 1,
        "doc_statement": 1,
        "scope": 1,
    }
    rows = {
        (r["kind"], r.get("use_case_type") or r.get("name") or r.get("scope_or_role")): r
        for r in result.rows
    }
    need = rows[("requirement", "log_ingestion")]
    assert need["min_tier"] == "Enterprise" and need["evidence_ids"] == [13]
    assert rows[("requirement", "incident_response")]["evidence_ids"] == []
    assert rows[("feature", "System Log API")]["min_tier"] == "Enterprise"
    assert rows[("scope", "okta.users.manage")]["evidence_ids"] == [35]
    assert "basis 'unknown'" in result.note


def test_licensing_filters_by_use_case_and_keeps_product_wide_facts(licensed):
    result = run_tool("licensing", {"product": "okta", "use_case_type": "incident_response"})
    kinds = Counter(r["kind"] for r in result.rows)
    assert kinds == {"requirement": 1, "tier": 2, "feature": 1, "doc_statement": 1, "scope": 1}
    logs = run_tool("licensing", {"product": "okta", "use_case_type": "log ingestion"})
    assert "scope" not in {r["kind"] for r in logs.rows}
    assert "not a known action" in run_tool("licensing", {"product": "okta", "action": "fly"}).error


def test_licensing_says_when_nothing_is_known(seeded):
    result = run_tool("licensing", {"product": "Cloudflare"})
    assert result.total == 0 and "No licence facts for Cloudflare" in result.note


# --- chronology, read_source and sql --------------------------------------------------------


@pytest.fixture
def dated(seeded):
    write(
        seeded,
        """
        UPDATE use_case SET date_added = '2021-05-01', date_source = 'git' WHERE integration_id = 1;
        UPDATE use_case SET date_added = '2020-02-03', date_source = 'changelog',
               version_added = '1.2.0', date_evidence_id = 40 WHERE integration_id = 6;
        """,
    )


def test_chronology_is_in_order_with_the_line_that_gives_the_date(dated):
    result = run_tool("chronology", {"product": "okta"})
    assert [r["date_added"] for r in result.rows] == ["2020-02-03", "2021-05-01", "unknown"]
    assert result.rows[0]["evidence_ids"] == [40, 32] and result.rows[1]["evidence_ids"] == [14]
    assert "date_source" not in result.rows[2]
    assert result.counts == {"Elastic": 1, "Microsoft Sentinel": 1, "Splunk SOAR": 1}
    assert "Splunk SOAR 2020-02-03" in result.note and "Elastic 2021-05-01" in result.note
    # A date is an upper bound, and the note has to say so.
    assert "the latest a use case can have been added" in result.note
    assert "1 without a known date" in result.note
    newest = run_tool("chronology", {"product": "okta", "newest_first": True})
    assert [r["date_added"] for r in newest.rows] == ["2021-05-01", "2020-02-03", "unknown"]


def test_chronology_filters_and_lists_an_integration_for_two_products_once(dated, seeded):
    found = run_tool("chronology", {"action": "contain host"})
    assert {r["action"] for r in found.rows} == {"isolate_host"}
    assert run_tool("chronology", {"platform": "elastic"}).total == 3
    write(seeded, "INSERT INTO integration_product (integration_id, product_id) VALUES (1, 4)")
    [both] = run_tool("chronology", {"platform": "elastic", "use_case_type": "log ingestion"}).rows[
        :1
    ]
    assert both["products"] == ["Okta", "Okta Verify"]
    none = run_tool("chronology", {"product": "cloudflare", "platform": "splunk soar"})
    assert none.total == 0 and "Searched 2 Splunk SOAR integrations" in none.note


@pytest.fixture
def on_disk(seeded, tmp_path, monkeypatch):
    from atlas.settings import get_settings

    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)
    file = tmp_path / "files" / "elastic" / "unit" / "file14.yml"
    file.parent.mkdir(parents=True)
    file.write_text("\n".join(["quote 14" if n == 14 else f"line {n}" for n in range(1, 101)]))
    (tmp_path / "files" / "elastic" / "unit" / "other.yml").write_text("not indexed")
    return file


def test_read_source_shows_the_lines_around_the_evidence(on_disk):
    for given in (14, "E14", "[E14]"):
        [row] = run_tool("read_source", {"evidence_id": given}).rows
        assert row["evidence_ids"] == [14] and row["quote"] == "quote 14"
    lines = row["lines"].splitlines()
    assert (lines[0], lines[5], lines[-1]) == ("9: line 9", "14: quote 14", "19: line 19")
    on_disk.write_text("all new")
    assert "14" in run_tool("read_source", {"evidence_id": 14}).error  # the file is shorter now


def test_read_source_says_when_the_file_changed_or_is_gone(on_disk):
    on_disk.write_text("\n".join("different" for _ in range(100)))
    assert "has changed" in run_tool("read_source", {"evidence_id": 14}).note
    gone = run_tool("read_source", {"evidence_id": 15})
    assert gone.rows[0]["quote"] == "quote 15" and "not stored" in gone.note
    assert "no evidence E999" in run_tool("read_source", {"evidence_id": 999}).note


def test_read_source_by_path_reads_only_files_of_the_index(on_disk):
    def read(path, **more):
        return run_tool("read_source", {"source_id": "elastic", "path": path, **more})

    cited = read("unit/file14.yml", line_start=10, line_end=20)
    assert cited.rows[0]["evidence_ids"] == [14]
    uncited = read("unit/file14.yml", line_start=50)
    assert uncited.rows[0]["evidence_ids"] == [] and "query_id" in uncited.note
    assert len(read("unit/file14.yml", line_end=100).rows[0]["lines"].splitlines()) == 60
    for path in ("unit/other.yml", "../../secret.txt", "C:/secret.txt"):
        refused = read(path)
        assert refused.total == 0 and "No indexed fact" in refused.note
    assert "give evidence_id" in run_tool("read_source", {"path": "unit/file14.yml"}).error


def query(sql):
    return run_tool("sql", {"query": sql})


def test_sql_rows_carry_the_evidence_they_select():
    result = query(
        "SELECT platform, count(*) AS n, "
        "array_agg(evidence_id ORDER BY evidence_id) AS evidence_ids "
        "FROM v_integration GROUP BY platform ORDER BY platform"
    )
    assert result.rows[0] == {"platform": "Elastic", "n": 3, "evidence_ids": [10, 12, 13]}
    plain = query("SELECT name FROM v_integration WHERE name LIKE '%Okta%' AND name <> ':x'")
    assert plain.total == 3 and "query_id" in plain.note
    products = query("SELECT p, count(*) FROM v_integration, unnest(products) AS p GROUP BY p")
    assert products.total == 3
    assert "Searched all 7 indexed" in query("SELECT 1 FROM v_integration WHERE false").note
    twice = query(
        "SELECT a.name, b.name FROM v_integration a JOIN v_integration b USING (platform)"
    )
    assert {"name", "name_2"} <= twice.rows[0].keys()


def test_sql_says_how_many_rows_there_are():
    result = query("SELECT a.name FROM v_integration a, v_integration b, v_integration c")
    assert (result.total, len(result.rows), result.truncated) == (343, 50, True)
    assert "of 343 rows" in result.note


def test_sql_mistakes_come_back_as_errors():
    refused = query("SELECT * FROM evidence")
    assert "'evidence' is not a view" in refused.error and not refused.rows
    assert "Columns: v_integration(integration_id" in query("SELECT x FROM v_integration").error


def test_sql_cites_no_row_of_a_union():
    result = query("SELECT evidence_id FROM v_integration UNION SELECT count(*) FROM v_integration")
    assert result.rows and all(r["evidence_ids"] == [] for r in result.rows)


def test_a_value_that_looks_like_an_id_is_not_a_source():
    from atlas.agent.citations import Backing

    result = query("SELECT 'E10' AS name, evidence_id FROM v_integration WHERE name = 'Cloudflare'")
    backing = Backing(question="?", results=[result], texts=[result.for_model(10_000)])
    assert backing.markers() == {"E13", result.query_id}

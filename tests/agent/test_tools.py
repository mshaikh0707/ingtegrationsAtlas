import json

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


def test_every_row_has_evidence_ids():
    calls = [
        ("resolve", {"text": "okta"}),
        ("find_integrations", {"product": "okta"}),
        ("find_integrations", {"category": "SIEM", "group_by": "product"}),
        ("find_integrations", {"category": "SIEM", "group_by": "platform"}),
        ("get_integration", {"integration_id": 1}),
        ("coverage", {}),
    ]
    assert {name for name, _ in calls} == set(TOOLS)
    for name, args in calls:
        result = run_tool(name, args)
        assert result.rows and result.query_id and not result.error
        assert all(isinstance(r["evidence_ids"], list) for r in result.rows)
        if name != "resolve":
            assert all(r["evidence_ids"] for r in result.rows)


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
        ({"target_schema": "ecs"}, {1}),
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


def test_get_integration_lists_parts_and_limits_them():
    result = run_tool("get_integration", {"integration_id": 1})
    assert result.counts == {"use_case": 1, "api_call": 1, "field_mapping": 12, "permission": 0}
    assert result.truncated and len(result.rows) == 1 + 1 + 1 + 10
    assert "permission" in result.note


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

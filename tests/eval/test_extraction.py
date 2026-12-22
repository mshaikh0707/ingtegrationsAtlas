import pytest
from atlas.eval.extraction import compare, evidence_validity, grouping
from atlas.eval.gold import GoldIntegration, GoldNames
from sqlalchemy import text

pytestmark = pytest.mark.db

AT = {"at": "f:1"}


def label(source_id, unit_key, version, **facts):
    return GoldIntegration(
        source_id=source_id,
        unit_key=unit_key,
        status="draft",
        version={"value": version, **AT},
        **facts,
    )


@pytest.fixture
def conn(seeded):
    with seeded.writer_engine().connect() as c:
        yield c


def numbers(result, field):
    s = result.scores[field]
    return s.right, s.found, s.matched, s.expected


def test_facts_are_matched_one_to_one(conn):
    gold = label(
        "splunk_soar",
        "cs",
        "7.0.5",
        use_cases=[
            {"raw_name": "Quarantine-Device", "type": ["remediation"], "action": ["isolate_host"]}
            | AT,
            {"raw_name": "list users", "type": ["incident_response"], **AT},
        ],
        endpoints=[
            {"method": "POST", "path": "/v1/devices/entities/{device_id}", "base": "/v1", **AT},
            {"method": "GET", "path": "/devices/entities/{id}", **AT},  # another method
        ],
        error_handling={"has_retry": True, "handles_429": True, **AT},
    )
    r = compare(conn, [gold])
    assert numbers(r, "version") == (1, 1, 1, 1)
    assert numbers(r, "use case") == (1, 1, 1, 2)
    assert numbers(r, "use-case type") == (0, 1, 0, 1)
    assert numbers(r, "use-case action") == (1, 1, 1, 1)
    assert numbers(r, "endpoint") == (1, 1, 1, 2)
    assert numbers(r, "error handling") == (1, 1, 1, 2)  # 429 is unknown: missed, not wrong
    assert {(m.field, m.kind, m.item) for m in r.misses if m.kind == "missed"} == {
        ("use case", "missed", "list users"),
        ("endpoint", "missed", "GET /devices/entities/{id}"),
        ("error handling", "missed", "handles_429: True"),
    }


def test_optional_facts_do_not_count_and_extra_ones_are_wrong(conn):
    optional = label("elastic", "okta", "9.9", optional_use_cases=[{"raw_name": "system", **AT}])
    r = compare(conn, [optional])
    assert numbers(r, "use case") == (0, 0, 0, 0)
    assert numbers(r, "endpoint") == (0, 1, 0, 0)
    assert numbers(r, "version") == (0, 1, 0, 1)


def test_mappings_count_only_in_labelled_files_and_accept_any_source(conn):
    gold = label(
        "elastic",
        "okta",
        "3.1.0",
        mapping_files=["data stream/pipeline.yml"],
        mappings=[
            {"source": ["actor.id", "json.actor.id"], "target": "okta.actor.id", **AT},
            {"source": ["x"], "target": "event.id", **AT},
        ],
    )
    r = compare(conn, [gold])
    # okta.actor.id -> user.id is stored and not labelled; the src_ rows are from another file
    assert numbers(r, "field mapping") == (1, 2, 1, 2)


def test_a_label_that_is_not_indexed_is_reported(conn):
    r = compare(conn, [label("elastic", "gone", "1")])
    assert r.scores == {} and r.misses[0].kind == "not indexed"


def test_grouping_compares_members_not_names(conn):
    def name(source_id, unit_key, product, unsure=None):
        return {
            "source_id": source_id,
            "unit_key": unit_key,
            "raw_name": "x",
            "product": product,
            "unsure": unsure,
        }

    names = [
        name("elastic", "okta", "Okta Inc"),  # other name, same members
        name("sentinel", "okta", "Okta Inc"),
        name("elastic", "cs", "Falcon"),
        name("sentinel", "cs", "Something else"),
        name("splunk_soar", "cs", "Falcon", unsure="two products"),
        name("elastic", "gone", "Gone"),
    ]
    r = grouping(conn, GoldNames(status="draft", names=names))
    assert (r.exact, r.names, r.unsure, r.not_indexed) == (2, 4, 1, 1)
    assert len(r.wrong) == 2


def test_evidence_is_read_again(conn, tmp_path):
    file = tmp_path / "files" / "elastic" / "unit" / "file10.yml"
    file.parent.mkdir(parents=True)
    file.write_text("\n" * 9 + "quote 10\n", encoding="utf-8")
    file.with_name("file11.yml").write_text("quote 11\n", encoding="utf-8")  # not on line 11
    r = evidence_validity(conn, tmp_path)
    total = conn.execute(text("SELECT count(*) FROM evidence")).scalar_one()
    assert (r.checked, r.valid, r.no_file, r.bad) == (2, 1, total - 2, [11])

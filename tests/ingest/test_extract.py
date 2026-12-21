import pytest
from atlas.ingest import extract
from atlas.ingest.discover import discover
from atlas.ingest.pipeline import extract as read_rules
from atlas.llm.gateway import LLMOutputError, LLMResult

CONSTS, HELPER = "src/consts.py", "src/helper.py"


@pytest.fixture
def unit(cfg, fetched):
    profile = cfg.profiles["splunk_soar"]
    [u] = [u for u in discover(profile, fetched("splunk_soar")) if u.unit_key == "crowdstrikeoauth"]
    return profile, u


def ev(path, line, quote):
    return {"path": path, "line_start": line, "line_end": line, "quote": quote}


ANSWER = {
    "use_cases": [
        {
            "raw_name": "get_device_id",
            "type": "asset_inventory",
            "ev": ev(
                CONSTS, 178, 'CROWDSTRIKE_GET_DEVICE_ID_ENDPOINT = "/devices/queries/devices/v1"'
            ),
        },
        {
            "raw_name": "invented",
            "type": "other",
            "ev": ev(CONSTS, 10, "this line is not in the file"),
        },
    ],
    "endpoints": [
        {
            "method": "GET",
            "url_or_path": "/devices/entities/devices/v2",
            "ev": ev(CONSTS, 179, '"/devices/entities/devices/v2"'),
        },
        {  # a real quote that does not show the path it is cited for
            "method": "POST",
            "url_or_path": "/real-time-response/combined/batch-command/v1",
            "ev": ev(CONSTS, 177, 'CROWDSTRIKE_OAUTH_TOKEN_ENDPOINT = "/oauth2/token"'),
        },
    ],
    "error_handling": {
        "has_retry": True,
        "logs_errors": None,
        "ev": ev(HELPER, 300, "# Token rejected. Refresh and retry once."),  # wrong line
    },
    "permissions": [{"scope_or_role": "GET", "ev": ev(CONSTS, 178, "GET")}],  # too short
}


def answering(monkeypatch, data, calls):
    def fake(role, messages, *, json_schema, cache_key):
        calls.append((role, cache_key, messages))
        return LLMResult(text=None, data=data, model="test")

    monkeypatch.setattr(extract, "complete", fake)


def test_only_quotes_found_in_the_files_are_kept(cfg, unit, monkeypatch):
    profile, u = unit
    calls = []
    answering(monkeypatch, ANSWER, calls)
    rec = read_rules(profile, u)
    before = len(rec.use_cases)
    stats = extract.deep_extract(cfg, profile, u, rec, "extract_local")

    [(role, _, messages)] = calls
    assert role == "extract_local" and "EXCERPTS:" in messages[1]["content"]
    added = rec.use_cases[before:]
    assert [(x.raw_name, x.via, x.ev.line_start) for x in added] == [("get_device_id", "llm", 178)]
    assert added[0].ev.path == f"crowdstrikeoauth/{CONSTS}"
    assert [e.url_or_path for e in rec.endpoints if e.via == "llm"] == [
        "/devices/entities/devices/v2"
    ]
    # The retry quote is found on its real line, not the cited one.
    assert rec.error_handling.has_retry and rec.error_handling.ev.line_start == 399
    assert rec.permissions == []
    assert stats["dropped_unverified"] == 3  # invented use case, unrelated endpoint, short quote


def test_the_same_unit_asks_with_the_same_cache_key(cfg, unit, monkeypatch):
    profile, u = unit
    calls = []
    answering(monkeypatch, {}, calls)
    extract.deep_extract(cfg, profile, u, read_rules(profile, u), "extract_local")
    extract.deep_extract(cfg, profile, u, read_rules(profile, u), "extract_local")
    assert calls[0][1] == calls[1][1]


def test_an_unusable_answer_is_counted_not_raised(cfg, unit, monkeypatch):
    profile, u = unit

    def broken(*args, **kwargs):
        raise LLMOutputError("not JSON")

    monkeypatch.setattr(extract, "complete", broken)
    rec = read_rules(profile, u)
    before = rec.model_dump()
    stats = extract.deep_extract(cfg, profile, u, rec, "extract_local")
    assert stats["failed_extraction"] == 1 and rec.model_dump() == before


def test_the_local_role_reads_a_smaller_budget(cfg, unit, monkeypatch):
    profile, u = unit
    calls = []
    answering(monkeypatch, {}, calls)
    extract.deep_extract(cfg, profile, u, read_rules(profile, u), "extract_local")
    excerpts = calls[0][2][1]["content"].split("EXCERPTS:\n", 1)[1]
    assert len(excerpts) <= cfg.models.roles["extract_local"].max_input_chars + 2000  # headers

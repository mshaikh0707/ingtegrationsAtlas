from datetime import UTC, datetime

import pytest
from atlas import trace
from atlas.agent import loop, sessions
from atlas.api import routes_runs, routes_sources
from atlas.api.app import app
from atlas.ingest import pipeline
from atlas.ingest.available import AvailableUnit, Catalogue
from atlas.llm.gateway import LLMResult, LLMUnavailable, ToolCall
from atlas.settings import get_settings
from fastapi.testclient import TestClient
from sqlalchemy import text

pytestmark = pytest.mark.db

ORIGIN = {"Origin": "http://localhost:5173"}


@pytest.fixture
def client(seeded):
    sessions.forget()
    with TestClient(app) as c:
        yield c
    sessions.forget()


@pytest.fixture
def model(monkeypatch):
    """Scripted model: queue replies or errors; see the messages it was sent."""

    class Model:
        def __init__(self):
            self.replies, self.sent = [], []

        def __call__(self, role, messages, **kw):
            self.sent.append([dict(m) for m in messages])
            reply = self.replies.pop(0)
            trace.llm_call(role=role, model="m", prompt=messages, response=str(reply))
            if isinstance(reply, Exception):
                raise reply
            return LLMResult(text=reply, model="m") if isinstance(reply, str) else reply

    m = Model()
    monkeypatch.setattr(loop.gateway, "complete", m)
    return m


def call(name, **args):
    return LLMResult(text=None, tool_calls=[ToolCall(id="x", name=name, args=args)], model="m")


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "db": True}


def test_ask_returns_the_answer_its_sources_and_the_run(client, model):
    model.replies = [call("find_integrations", product="Okta"), "There are 3 [Q1]. Okta [E10]."]
    r = client.post("/ask", json={"question": "How many integrations exist for Okta?"})
    assert r.status_code == 200
    body = r.json()
    assert body["answer"].startswith("There are 3 [1].")
    assert [c["kind"] for c in body["citations"]] == ["query", "source"]
    assert body["citations"][1]["url"] == "https://example.com/file10#L10"
    assert body["run_id"].startswith("run_") and set(body["usage"]) == {
        "input_tokens",
        "output_tokens",
        "cost_usd",
        "latency_ms",
    }


def test_a_follow_up_keeps_the_names_and_turns_of_its_session(client, model):
    model.replies = [call("find_integrations", product="Okta"), "There are 3 [Q1]."]
    first = {"question": "How many integrations exist for Okta?", "session_id": "s-1"}
    assert client.post("/ask", json=first).status_code == 200
    model.replies = [call("find_integrations", product="Okta", platform="Elastic"), "One [Q1]."]
    follow_up = {"question": "Which of them are on Elastic?", "session_id": "s-1"}
    assert client.post("/ask", json=follow_up).json()["answer"].startswith("One [1].")
    sent = model.sent[-2]  # the first request of the second question
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "user"]
    assert sent[1]["content"] == first["question"] and sent[2]["content"] == "There are 3."
    assert "product: Okta" in sent[3]["content"] and "platform: Elastic" in sent[3]["content"]

    model.replies = [call("find_integrations", product="Okta"), "There are 3 [Q1]."]
    other = {"question": "Which of them are on Elastic?", "session_id": "s-2"}
    client.post("/ask", json=other)
    assert "product: Okta" not in model.sent[-2][1]["content"]  # another session knows nothing


@pytest.mark.parametrize(
    "body",
    [
        {"question": ""},
        {"question": "   "},
        {"question": "x" * 1001},
        {"question": "q", "session_id": "no spaces"},
        {"query": "wrong name"},
    ],
)
def test_bad_questions_are_refused(client, body):
    assert client.post("/ask", json=body).status_code == 422


def test_a_body_must_be_json(client):
    # Other sites can send plain text without asking first, but not JSON.
    r = client.post("/ask", content='{"question": "q"}', headers={"Content-Type": "text/plain"})
    assert r.status_code == 422


def test_a_model_failure_is_a_readable_503_with_cors(client, model, seeded):
    model.replies = [LLMUnavailable("The model m for 'agent' is not available (AuthError).")]
    r = client.post("/ask", json={"question": "Okta?"}, headers=ORIGIN)
    assert r.status_code == 503
    assert r.json()["detail"].endswith("(AuthError).")
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"
    with seeded.writer_engine().connect() as c:
        status = c.execute(text("SELECT status FROM run WHERE id = :i"), {"i": r.json()["run_id"]})
        assert status.scalar_one() == "failed"


def test_cors_allows_only_the_front_end(client):
    def preflight(origin):
        headers = {"Origin": origin, "Access-Control-Request-Method": "POST"}
        return client.options("/ask", headers=headers).headers.get("access-control-allow-origin")

    assert preflight("http://localhost:5173") == "http://localhost:5173"
    assert preflight("https://elsewhere.example") is None


def test_coverage_lists_every_platform_and_focus_product(client):
    body = client.get("/coverage").json()
    assert body["platforms"] == [
        "Datadog",
        "Elastic",
        "Microsoft Sentinel",
        "Splunk",
        "Splunk SOAR",
    ]
    assert body["products"] == ["Cloudflare", "CrowdStrike Falcon", "Okta"]
    assert body["totals"] == {
        "Datadog": 0,
        "Elastic": 3,
        "Microsoft Sentinel": 2,
        "Splunk": 0,
        "Splunk SOAR": 2,
    }
    okta = {(c["platform"], c["category"]) for c in body["cells"] if c["product"] == "Okta"}
    assert okta == {("Elastic", "SIEM"), ("Microsoft Sentinel", "SIEM"), ("Splunk SOAR", "SOAR")}
    soar = client.get("/coverage", params={"category": "SOAR"}).json()
    assert {c["category"] for c in soar["cells"]} == {"SOAR"}
    everything = client.get("/coverage", params={"focus_only": False}).json()
    assert "Okta Verify" not in everything["products"]  # it has no integration
    assert client.get("/coverage", params={"category": "XDR"}).status_code == 422


def test_stats(client):
    body = client.get("/stats").json()
    assert body["integrations"] == 7 and body["products"] == 3 and body["focus_products"] == 3
    assert body["by_platform"] == {"Elastic": 3, "Microsoft Sentinel": 2, "Splunk SOAR": 2}
    assert body["by_layer"] == {"catalog": 5, "deep": 2}
    assert body["by_category"] == {"SIEM": 4, "SOAR": 3, "Observability": 0}
    assert body["field_mappings"] == {"Elastic": 17, "Microsoft Sentinel": 7}
    assert body["endpoints"] == 2
    assert body["last_ingest"] is None


def test_runs_show_each_step_with_its_evidence(client, model):
    model.replies = [call("find_integrations", product="Okta"), "There are 3 [Q1]."]
    run_id = client.post("/ask", json={"question": "Okta?"}).json()["run_id"]
    [summary] = client.get("/runs", params={"kind": "ask"}).json()
    assert (summary["id"], summary["status"]) == (run_id, "ok")
    assert summary["input"]["question"] == "Okta?"
    assert client.get("/runs", params={"kind": "ingest"}).json() == []

    detail = client.get(f"/runs/{run_id}").json()
    assert len(detail["llm_calls"]) == 2 and detail["llm_calls"][0]["prompt"]
    [step] = detail["tool_calls"]
    assert (step["tool"], step["row_count"]) == ("find_integrations", 3)
    assert step["at"] and step["evidence"][0]["link"].startswith("https://example.com/")
    assert client.get("/runs/run_nope").status_code == 404
    assert client.get("/runs", params={"kind": "nope"}).status_code == 422


@pytest.fixture
def stored(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)
    folder = tmp_path / "files" / "elastic" / "okta" / "data stream"
    folder.mkdir(parents=True)
    (folder / "pipeline.yml").write_bytes(b"\xef\xbb\xbfone\ntwo\nthree\n<script>x</script>\n")
    (tmp_path / "secret.txt").write_text("no", "utf-8")
    return tmp_path


def test_stored_files_are_served_as_text(client, stored):
    r = client.get("/files/elastic/okta/data%20stream/pipeline.yml")
    assert r.status_code == 200 and r.text.startswith("one\ntwo")  # without the BOM
    assert r.headers["content-type"].startswith("text/plain")
    assert r.headers["x-content-type-options"] == "nosniff"
    part = client.get(
        "/files/elastic/okta/data%20stream/pipeline.yml", params={"start": 2, "end": 3}
    )
    assert part.text == "two\nthree"


@pytest.mark.parametrize(
    ("path", "status"),
    [
        ("/files/elastic/okta/%2E%2E/%2E%2E/%2E%2E/secret.txt", 400),
        ("/files/elastic/..%2F..%2F..%2Fsecret.txt", 400),
        ("/files/elastic/okta%5C..%5C..%5Csecret.txt", 400),
        ("/files/elastic/C:%5Csecret.txt", 400),
        ("/files/elastic/okta/missing.yml", 404),
        ("/files/nope/okta/data%20stream/pipeline.yml", 404),
    ],
)
def test_only_stored_files_of_a_known_source_are_served(client, stored, path, status):
    assert client.get(path).status_code == status


def test_ingest_starts_in_the_background(client, monkeypatch):
    def fake(source_ids, *, reextract, selected_only, limit, on_start, **rest):
        assert (source_ids, reextract, selected_only, limit) == (["elastic"], True, False, 20)
        assert rest == {"units": None, "deep": False, "offline": False, "list_only": False}
        on_start("run_started")

    monkeypatch.setattr(routes_runs, "ingest", fake)
    r = client.post("/ingest", json={"source_ids": ["elastic"], "reextract": True, "limit": 20})
    assert (r.status_code, r.json()) == (202, {"run_id": "run_started"})


def test_ingest_requests_are_checked(client, seeded):
    assert client.post("/ingest", json={"source_ids": ["moon"]}).status_code == 422
    assert client.post("/ingest").status_code == 422  # a JSON body is required
    assert client.post("/ingest", json={"limit": 0}).status_code == 422
    assert client.post("/ingest", json={"limit": 5, "selected_only": True}).status_code == 422
    lock = seeded.writer_engine().connect().execution_options(isolation_level="AUTOCOMMIT")
    try:
        lock.execute(text("SELECT pg_advisory_lock(:k)"), {"k": pipeline.LOCK_KEY})
        r = client.post("/ingest", json={})
        assert r.status_code == 409 and "Another ingest is running" in r.json()["detail"]
    finally:
        lock.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": pipeline.LOCK_KEY})
        lock.close()


def test_chosen_integrations_are_ingested(client, monkeypatch):
    asked = {}

    def fake(source_ids, *, on_start, **kw):
        asked.update(kw)
        on_start("run_units")

    monkeypatch.setattr(routes_runs, "ingest", fake)
    units = ["elastic:packages/okta", "splunk_soar:okta"]
    r = client.post("/ingest", json={"units": units, "deep": True, "offline": True})
    assert (r.status_code, r.json()) == (202, {"run_id": "run_units"})
    assert (asked["units"], asked["deep"], asked["offline"]) == (units, True, True)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"units": ["okta"]}, "is not SOURCE:KEY"),
        ({"units": ["moon:okta"]}, "unknown source"),
        ({"units": ["elastic:packages/okta"], "limit": 5}, "not both"),
        ({"units": ["elastic:packages/okta"], "source_ids": ["sentinel"]}, "not in source_ids"),
        ({"deep": True}, "named in units"),
        ({"list_only": True, "limit": 5}, "only source_ids"),
    ],
)
def test_a_bad_choice_of_integrations_is_refused(client, body, message):
    r = client.post("/ingest", json=body)
    assert r.status_code == 422 and message in r.json()["detail"]


def test_available_integrations_say_what_is_indexed(client, seeded, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)
    empty = client.get("/sources/elastic/available").json()
    assert (empty["fetched_at"], empty["rows"]) == (None, [])
    with seeded.writer_engine().connect() as c:
        key, stored = c.execute(
            text("SELECT unit_key, id FROM integration WHERE source_id = 'elastic' LIMIT 1")
        ).one()
    units = [
        AvailableUnit(unit_key=key, name="Okta", folder="okta"),
        AvailableUnit(unit_key="packages/zzz", name="Zzz", folder="zzz"),
    ]
    listed = Catalogue(fetched_at=datetime(2026, 12, 20, tzinfo=UTC), units=units)
    monkeypatch.setattr(routes_sources, "catalogue", lambda profile, data_dir: listed)
    rows = client.get("/sources/elastic/available").json()["rows"]
    assert rows[0]["status"] in ("indexed", "deep") and rows[0]["integration_id"] == stored
    assert rows[0]["focus_product"] == "Okta"
    assert rows[1] == {
        "unit_key": "packages/zzz",
        "name": "Zzz",
        "folder": "zzz",
        "focus_product": None,
        "status": "available",
        "integration_id": None,
    }
    assert client.get("/sources/moon/available").status_code == 404
    assert client.get("/sources/vendor_licensing/available").status_code == 422


def test_an_ingest_left_running_is_marked_failed(seeded):
    with seeded.writer_engine().begin() as c:
        c.execute(text("INSERT INTO run (id, kind) VALUES ('run_dead', 'ingest')"))
    with pipeline._alone():
        pass
    with seeded.writer_engine().connect() as c:
        row = c.execute(text("SELECT status, error FROM run WHERE id = 'run_dead'")).one()
    assert tuple(row) == ("failed", "stopped before it finished")


def ids(client, **params):
    body = client.get("/integrations", params=params).json()
    return body["total"], [r["integration_id"] for r in body["rows"]]


def test_integrations_are_listed_by_product_then_platform(client):
    assert ids(client) == (7, [3, 2, 5, 7, 1, 4, 6])
    assert ids(client, limit=2, offset=2) == (7, [5, 7])
    assert ids(client, product="Okta", platform="Splunk SOAR") == (1, [6])
    assert ids(client, platform="Elastic", category="SIEM") == (3, [3, 2, 1])
    assert ids(client, category="SOAR") == (3, [5, 7, 6])


def test_a_source_is_browsed_by_product_then_integration(client):
    body = client.get("/sources/sentinel/products").json()
    assert (body["source_id"], body["platform"], body["integrations"]) == (
        "sentinel",
        "Microsoft Sentinel",
        2,
    )
    by_name = {p["product"]: p for p in body["products"]}
    assert set(by_name) == {"Okta", "CrowdStrike Falcon"}
    assert by_name["CrowdStrike Falcon"] == {
        "product": "CrowdStrike Falcon",
        "is_focus": True,
        "integrations": 1,
        "deep": 1,
        "use_cases": 1,
        "categories": ["SOAR"],
    }
    listed = client.get("/integrations", params={"source": "sentinel", "product": "Okta"}).json()
    assert [r["name"] for r in listed["rows"]] == ["Okta Single Sign-On"]
    assert client.get("/sources/nosuch/products").status_code == 404


def test_graph_links_products_to_the_platforms_they_are_on(client):
    body = client.get("/graph").json()
    links = {p["product"]: {x["platform"]: x for x in p["links"]} for p in body["products"]}
    assert set(links["Okta"]) == {"Elastic", "Microsoft Sentinel", "Splunk SOAR"}
    assert links["CrowdStrike Falcon"]["Splunk SOAR"] == {
        "platform": "Splunk SOAR",
        "integrations": 1,
        "deep": 1,
        "capabilities": [{"type": "incident_response", "category": "SOAR", "use_cases": 1}],
    }
    platforms = {p["platform"]: p for p in body["platforms"]}
    assert platforms["Elastic"]["indexed"] and platforms["Elastic"]["schemas"]["ECS"] > 1
    # Configured but never read: unknown, not empty.
    assert platforms["Datadog"] == {
        "platform": "Datadog",
        "indexed": False,
        "integrations": 0,
        "schemas": {},
    }


def test_product_graph_connects_each_integration_with_evidence(client):
    body = client.get("/graph/products/falcon").json()
    assert body["product"] == "CrowdStrike Falcon"
    assert [i["integration_id"] for i in body["integrations"]] == [2, 5, 7]
    [endpoint] = body["endpoints"]
    assert (endpoint["integration_id"], endpoint["host"]) == (7, None)
    assert {(x["integration_id"], x["type"]) for x in body["capabilities"]} == {
        (2, "alert_ingestion"),
        (5, "incident_response"),
        (7, "incident_response"),
    }
    assert {(x["integration_id"], x["schema"]) for x in body["schemas"]} >= {(2, "ECS")}
    facts = [x for k in ("integrations", "endpoints", "capabilities", "schemas") for x in body[k]]
    assert all(str(x["evidence_id"]) in body["evidence"] for x in facts)
    assert client.get("/graph/products/nosuch").status_code == 404


def test_integrations_are_found_by_name_alias_or_api_path(client):
    assert ids(client, q="falcon") == (3, [2, 5, 7])  # an alias of CrowdStrike Falcon
    assert ids(client, q="Single Sign") == (1, [4])
    assert ids(client, q="/api/v1/logs") == (1, [1])
    assert ids(client, q="%") == (0, [])  # matched as text, not as a pattern


def test_an_integration_row_says_what_it_implements(client):
    rows = {r["integration_id"]: r for r in client.get("/integrations").json()["rows"]}
    okta = rows[1]
    assert (okta["name"], okta["platform"], okta["version"]) == ("Okta", "Elastic", "3.1.0")
    assert (okta["use_cases"], okta["endpoints"], okta["mappings"]) == (1, 1, 15)
    assert okta["categories"] == ["SIEM"] and okta["products"] == ["Okta"]
    assert okta["has_retry"] is None  # not known, which is not "no"
    assert okta["url"] == "https://example.com/file10#L10"
    assert rows[7]["has_retry"] is True
    assert rows[7]["url"] == "/files/splunk_soar/unit/file31.yml#L31-L31"  # no url: the stored file
    assert client.get("/integrations", params={"category": "XDR"}).status_code == 422
    assert client.get("/integrations", params={"limit": 501}).status_code == 422


def test_an_integration_in_detail_with_its_evidence(client):
    soar = client.get("/integrations/7").json()
    assert soar["integration"]["name"] == "CrowdStrike OAuth" and soar["source_id"] == "splunk_soar"
    assert soar["aliases"] == ["crowdstrike", "falcon"]
    [uc] = soar["use_cases"]
    assert (uc["raw_name"], uc["action"], uc["category"]) == (
        "quarantine device",
        "isolate_host",
        "SOAR",
    )
    assert uc["evidence"]["link"] == "https://example.com/file33#L33"
    [ep] = soar["endpoints"]
    assert (ep["method"], ep["path_template"]) == ("POST", "/devices/entities/{id}")
    assert ep["auth"] == "oauth2_client_credentials" and ep["evidence"]["id"] == 34
    handling = soar["error_handling"]
    assert handling["has_retry"] is True and handling["evidence"]["id"] == 35
    assert soar["evidence"]["link"] == "/files/splunk_soar/unit/file31.yml#L31-L31"

    okta = client.get("/integrations/1").json()
    assert okta["version_evidence"]["id"] == 11 and len(okta["mappings"]) == 15
    assert okta["error_handling"] is None  # its endpoint has no error handling read
    first = okta["mappings"][0]
    assert first["evidence"]["quote"] == "quote 18" and first["target_schema"] == "ECS"
    assert client.get("/integrations/999").status_code == 404


def test_sources_list_each_profile_with_what_was_read(client, seeded, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)
    (tmp_path / "splunk").mkdir()
    for name in ["a.tgz", "b.spl", "notes.txt"]:
        (tmp_path / "splunk" / name).write_text("x")
    with seeded.writer_engine().begin() as c:
        c.execute(
            text(
                "INSERT INTO run (id, kind, status, started_at, input, counts) VALUES "
                "('run_all', 'ingest', 'ok', now() - interval '2 hours', '{\"source_ids\": null}',"
                ' \'{"new": 3, "sources": {"elastic": {"new": 3, "fetch_s": 1.5}}}\'),'
                "('run_one', 'ingest', 'ok', now() - interval '1 hour',"
                ' \'{"source_ids": ["sentinel"]}\', \'{"sources": {"sentinel": {"changed": 2}}}\'),'
                "('run_now', 'ingest', 'running', now(), '{\"source_ids\": [\"elastic\"]}', NULL)"
            )
        )
    body = client.get("/sources").json()
    rows = {s["id"]: s for s in body["sources"]}
    assert list(rows) == sorted(rows) and {"elastic", "sentinel", "splunk_addons"} <= set(rows)
    assert body["running"]["id"] == "run_now"

    elastic = rows["elastic"]
    assert (elastic["integrations"], elastic["deep"], elastic["indexed"]) == (3, 0, True)
    assert elastic["profile_changed"]  # the seed's hash is not the profile's
    assert elastic["last_run"]["run_id"] == "run_all"  # the running one is not finished
    assert elastic["last_run"]["counts"] == {"new": 3, "fetch_s": 1.5}
    assert elastic["profile"].startswith("id: elastic")
    assert elastic["fetch_mode"] == "git" and elastic["packages"] is None

    sentinel = rows["sentinel"]
    assert (sentinel["integrations"], sentinel["deep"]) == (2, 1)
    assert sentinel["last_run"]["run_id"] == "run_one"

    addons = rows["splunk_addons"]
    assert (addons["indexed"], addons["packages"], addons["integrations"]) == (False, 2, 0)
    assert addons["locations"] == [(tmp_path / "splunk").as_posix()]
    assert addons["last_run"]["counts"] == {}


GOOD_PROFILE = """
id: example_src
platform: Example
default_categories: [SIEM]
fetch: {mode: git, repo: "https://example.com/integrations.git"}
unit: {glob: "*", require: [manifest.json]}
roles: {manifest: [manifest.json]}
rules: {name: [{role: manifest, jmespath: title}]}
"""


@pytest.mark.parametrize(
    ("profile", "ok", "problem"),
    [
        (GOOD_PROFILE, True, None),
        (GOOD_PROFILE.replace("repo: ", "path: "), False, "needs 'repo'"),
        (GOOD_PROFILE.replace("role: manifest", "role: docs"), False, "role 'docs'"),
        (GOOD_PROFILE.replace("example_src", "Example-Src"), False, "lowercase"),
        ("a: &x [1]\nb: *x", False, "anchors"),
        ("- 1", False, "mapping"),
        ("id: [", False, "Invalid YAML"),
    ],
)
def test_a_new_profile_is_checked_and_not_saved(client, profile, ok, problem):
    r = client.post("/sources/check", json={"profile": profile})
    body = r.json()
    assert r.status_code == 200 and body["ok"] is ok, body
    if problem:
        assert any(problem in p for p in body["problems"]), body["problems"]
    assert not (get_settings().config_dir / "sources" / "example_src.yaml").exists()


def test_checking_a_configured_profile_says_it_exists(client):
    profile = (get_settings().config_dir / "sources" / "elastic.yaml").read_text("utf-8")
    body = client.post("/sources/check", json={"profile": profile}).json()
    assert (body["ok"], body["id"], body["exists"]) == (True, "elastic", True)
    assert client.post("/sources/check", json={"profile": "x" * 50_001}).status_code == 422


@pytest.fixture
def outbox_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ATLAS_EXTRACT_ROLE", "extract_session")
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def test_integrations_are_chosen_for_a_deep_read_and_shown_with_their_state(
    client, seeded, outbox_dir
):
    body = client.get("/selection").json()
    assert body["rows"] == [] and body["offline"] and body["waiting_answers"] == 0
    assert body["extract_model"].startswith("session/")

    r = client.post("/selection", json={"integration_ids": [6, 2, 6, 999]})
    assert r.json() == {"added": 2, "unknown": [999]}
    assert client.post("/selection", json={"integration_ids": [6]}).json()["added"] == 0
    assert client.post("/selection", json={"integration_ids": [999]}).status_code == 404
    assert client.post("/selection", json={"integration_ids": []}).status_code == 422

    with seeded.writer_engine().begin() as c:
        keys = dict(
            c.execute(text("SELECT id, unit_key FROM integration WHERE id IN (2, 6)")).all()
        )
        c.execute(
            text(
                "UPDATE deep_selection SET last_error = 'Waiting for an answer from session/x' "
                "WHERE unit_key = :u"
            ),
            {"u": keys[6]},
        )
    rows = {r["integration_id"]: r for r in client.get("/selection").json()["rows"]}
    assert (rows[2]["status"], rows[6]["status"]) == ("queued", "waiting")
    assert rows[6]["products"] == ["Okta"] and rows[6]["platform"] == "Splunk SOAR"

    source = rows[6]["source_id"]
    assert client.delete(f"/selection/{source}/{keys[6]}").status_code == 204
    assert client.delete(f"/selection/{source}/{keys[6]}").status_code == 404
    assert [r["integration_id"] for r in client.get("/selection").json()["rows"]] == [2]


def test_a_selected_ingest_needs_a_selection(client, monkeypatch):
    def fake(source_ids, *, reextract, selected_only, limit, on_start, **rest):
        assert selected_only
        on_start("run_selected")

    monkeypatch.setattr(routes_runs, "ingest", fake)
    assert client.post("/ingest", json={"selected_only": True}).status_code == 422
    client.post("/selection", json={"integration_ids": [6]})
    r = client.post("/ingest", json={"selected_only": True})
    assert (r.status_code, r.json()) == (202, {"run_id": "run_selected"})


# --- POST /brief -----------------------------------------------------------------------------


def test_a_brief_lists_the_other_platforms_use_cases_and_endpoints(client, model):
    model.replies = [
        "Okta logs are read on Elastic [E14]. It also runs scans [E99]. Nothing backs this."
    ]
    r = client.post("/brief", json={"product": "okta", "platform": "datadog"})
    assert r.status_code == 200
    b = r.json()
    assert (b["product"], b["platform"], b["exists"]) == ("Okta", "Datadog", False)
    assert b["other_platforms"] == ["Elastic", "Microsoft Sentinel", "Splunk SOAR"]
    # Only the sentence with a supplied id is kept, renumbered from 1.
    assert b["summary"] == "Okta logs are read on Elastic [1]." and b["summary_by"] == "model"
    rows = {r["use_case"]: r for rs in b["sections"].values() for r in rs}
    assert set(b["sections"]) == {"log_ingestion", "incident_response"}
    assert {"system", "sso logs", "disable user"} <= set(rows)
    assert not any(r["on_target"] for r in rows.values())
    assert [(e["method"], e["path"]) for e in b["endpoints"]] == [("GET", "/api/v1/logs")]
    assert b["stats"] == {"other_platforms": 3, "use_cases": 3, "to_build": 3, "sources": 14}
    # Every cited number points at a citation, and every citation at supplied evidence.
    ids = {c["id"]: c["evidence_id"] for c in b["citations"]}
    assert ids[1] == 14 and sorted(ids) == list(range(1, len(ids) + 1))
    assert all(e["cite"] in ids for e in b["endpoints"] + b["mappings"])
    assert 99 not in ids.values()
    # Only the facts were sent, each with its id.
    assert "[E17]" in model.sent[0][1]["content"]
    [run] = client.get("/runs", params={"kind": "brief"}).json()
    assert run["id"] == b["run_id"] and run["status"] == "ok"


def test_a_brief_marks_use_cases_the_target_already_has(client, model):
    model.replies = ["Nothing cited."]
    b = client.post("/brief", json={"product": "CrowdStrike", "platform": "Splunk SOAR"}).json()
    assert b["exists"] and [x["integration"] for x in b["on_target"]] == ["CrowdStrike OAuth"]
    [row] = [r for r in b["sections"]["incident_response"] if r["action"] == "isolate_host"]
    assert row["on_target"] and row["platforms"][0]["platform"] == "Microsoft Sentinel"
    # The model cited nothing it was given, so the rows wrote the summary.
    assert b["summary_by"] == "rules" and b["summary_note"]
    assert b["summary"].startswith("CrowdStrike Falcon has 2 use cases on Elastic [")


def test_a_brief_without_a_model_still_returns_the_rows(client, model):
    model.replies = [LLMUnavailable("no provider")]
    r = client.post("/brief", json={"product": "Cloudflare", "platform": "Microsoft Sentinel"})
    assert r.status_code == 200
    b = r.json()
    assert b["summary_by"] == "rules" and "no provider" in b["summary_note"]
    assert b["stats"]["use_cases"] == 1 and "[1]" in b["summary"]


def test_a_brief_needs_a_known_product_and_platform(client):
    r = client.post("/brief", json={"product": "Nope Corp", "platform": "Elastic"})
    assert r.status_code == 404
    r = client.post("/brief", json={"product": "Okta", "platform": "Nowhere"})
    assert r.status_code == 422 and "Platforms:" in r.json()["detail"]
    assert client.post("/brief", json={"product": "", "platform": "Elastic"}).status_code == 422


# --- GET /products/{name} -------------------------------------------------------------------


def test_a_product_lists_its_integrations_and_use_cases_on_every_platform(client):
    r = client.get("/products/crowdstrike")  # any alias
    assert r.status_code == 200
    p = r.json()
    assert (p["product"], p["vendor"], p["is_focus"]) == ("CrowdStrike Falcon", "CrowdStrike", True)
    assert {"falcon", "crowdstrike"} <= set(p["aliases"])
    assert [i["platform"] for i in p["integrations"]] == [
        "Elastic",
        "Microsoft Sentinel",
        "Splunk SOAR",
    ]
    isolate = [u for u in p["use_cases"] if u["action"] == "isolate_host"]
    assert {u["platform"] for u in isolate} == {"Microsoft Sentinel", "Splunk SOAR"}
    assert all(str(u["evidence_id"]) in p["evidence"] for u in p["use_cases"])
    assert p["licence"] == [] and p["priorities"] == []
    assert "Datadog" in p["platforms"] and "Datadog" not in p["indexed"]


def test_an_unknown_product_is_a_404(client):
    assert client.get("/products/Nope Corp").status_code == 404

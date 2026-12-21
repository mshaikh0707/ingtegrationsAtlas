import shutil
from pathlib import Path

import httpx
import pytest
import yaml
from atlas.api import routes_settings
from atlas.api.app import app
from atlas.config import edit
from atlas.config.loader import get_config
from atlas.settings import get_settings
from fastapi.testclient import TestClient

pytestmark = pytest.mark.db

CONFIG = Path(__file__).parents[2] / "config"
KEY = "sk-ant-test-0000000000wxyz"


@pytest.fixture
def client(test_db, tmp_path, monkeypatch):
    """A copy of config/ and a .env of its own; provider requests are scripted."""
    shutil.copytree(CONFIG, tmp_path / "config")
    env = tmp_path / ".env"
    env.write_text(f"# local\nDATABASE_URL=keep-me\nANTHROPIC_API_KEY={KEY}\n", "utf-8")
    monkeypatch.setattr(edit, "ENV_FILE", env)
    monkeypatch.setenv("ATLAS_CONFIG_DIR", str(tmp_path / "config"))
    for k, v in {
        "ANTHROPIC_API_KEY": KEY,
        "OPENAI_API_KEY": "",
        "ATLAS_EXTRACT_ROLE": "extract",
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("OLLAMA_API_BASE", "http://localhost:11434")
    sent = []

    def get(url, headers, timeout):
        sent.append((url, headers))
        if "11434" in url:
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:3b"}]})
        ok = headers.get("x-api-key") == KEY
        return httpx.Response(200 if ok else 401, json={})

    monkeypatch.setattr(routes_settings, "_http_get", get)
    get_settings.cache_clear()
    get_config.cache_clear()
    with TestClient(app) as c:
        c.sent, c.dir = sent, tmp_path
        yield c
    get_settings.cache_clear()
    get_config.cache_clear()


def test_settings_show_providers_roles_and_limits_but_never_a_key(client):
    body = client.get("/settings").json()
    assert KEY not in str(body)
    providers = {p["id"]: p for p in body["providers"]}
    [field] = providers["anthropic"]["fields"]
    assert (field["is_set"], field["value"], field["last4"]) == (True, None, "wxyz")
    assert providers["anthropic"]["configured"] and not providers["openai"]["configured"]
    assert "ollama_chat/qwen2.5:3b" in {m["id"] for m in providers["ollama"]["models"]}
    roles = {r["role"]: r for r in body["roles"]}
    assert roles["extract"]["in_use"] and not roles["extract_local"]["in_use"]
    assert (
        roles["agent"]["provider"] == "anthropic" and roles["agent_local"]["provider"] == "ollama"
    )
    assert roles["extract_session"]["provider"] == "session"
    assert body["extract_roles"] == ["extract", "extract_local", "extract_session"]
    assert body["limits"]["tool_max_rows"] == 50


def test_a_provider_test_says_whether_the_values_work(client):
    ok = client.post("/settings/test", json={"provider": "anthropic"}).json()
    assert ok["ok"] and ok["checked"] == "request"
    bad = client.post(
        "/settings/test",
        json={"provider": "anthropic", "values": {"ANTHROPIC_API_KEY": "sk-wrong-key"}},
    ).json()
    assert not bad["ok"] and "HTTP 401" in bad["message"] and "sk-wrong" not in bad["message"]
    empty = client.post("/settings/test", json={"provider": "openai"}).json()
    assert not empty["ok"] and empty["message"] == "Fill in API key first."
    cloud = client.post(
        "/settings/test", json={"provider": "bedrock", "values": {"AWS_REGION_NAME": "us-east-1"}}
    ).json()
    assert cloud["ok"] and cloud["checked"] == "fields"
    assert client.post("/settings/test", json={"provider": "moon"}).status_code == 404
    r = client.post("/settings/test", json={"provider": "openai", "values": {"PATH": "x"}})
    assert r.status_code == 422


def test_a_dry_run_shows_the_files_and_changes_nothing(client):
    before = (client.dir / "config/models.yaml").read_text("utf-8")
    r = client.put(
        "/settings",
        json={
            "roles": {"extract": "openai/gpt-4o-mini"},
            "env": {"OPENAI_API_KEY": "sk-new-key-123456"},
            "dry_run": True,
        },
    ).json()
    assert not r["saved"] and r["changed"] == ["extract model", "OPENAI_API_KEY"]
    assert 'extract:  {model: "openai/gpt-4o-mini"' in r["models_yaml"]
    assert '"openai/gpt-4o-mini": {input: 0.0, output: 0.0}' in r["models_yaml"]
    assert "OPENAI_API_KEY=••••••••3456" in r["env_preview"] and "keep-me" not in r["env_preview"]
    assert (client.dir / "config/models.yaml").read_text("utf-8") == before


def test_saving_writes_both_files_keeps_the_rest_and_applies_at_once(client):
    r = client.put(
        "/settings",
        json={
            "roles": {"agent_local": "ollama_chat/llama3.1:8b"},
            "limits": {"tool_max_rows": 80},
            "env": {"ANTHROPIC_API_KEY": None},
            "extract_role": "extract_session",
        },
    ).json()
    assert r["saved"]
    text = (client.dir / "config/models.yaml").read_text("utf-8")
    assert "# Used instead of `agent` when ATLAS_AGENT_ROLE=agent_local" in text  # comments kept
    data = yaml.safe_load(text)
    assert data["roles"]["agent_local"]["options"] == {"num_ctx": 8192}
    assert data["limits"]["tool_max_rows"] == 80
    env = (client.dir / ".env").read_text("utf-8")
    assert "DATABASE_URL=keep-me" in env and "ANTHROPIC_API_KEY=\n" in env
    assert "ATLAS_EXTRACT_ROLE=extract_session" in env
    body = client.get("/settings").json()  # the API reads the new files without a restart
    assert body["extract_role"] == "extract_session" and body["limits"]["tool_max_rows"] == 80
    assert not {p["id"]: p for p in body["providers"]}["anthropic"]["configured"]


@pytest.mark.parametrize(
    "change",
    [
        {"roles": {"moon": "x/y"}},
        {"roles": {"agent": "bad model id with spaces"}},
        {"limits": {"tool_max_rows": 0}},
        {"limits": {"speed": 3}},
        {"env": {"DATABASE_URL": "postgres://elsewhere"}},
        {"env": {"OPENAI_API_KEY": "two\nlines"}},
        {"extract_role": "agent"},
    ],
)
def test_bad_changes_are_refused_and_nothing_is_written(client, change):
    before = (client.dir / ".env").read_text("utf-8")
    assert client.put("/settings", json=change).status_code == 422
    assert (client.dir / ".env").read_text("utf-8") == before

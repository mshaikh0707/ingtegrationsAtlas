import json
import os
from pathlib import Path

import litellm
import pytest
from atlas import trace
from atlas.config.loader import load_all
from atlas.config.models import ModelsConfig
from atlas.llm import gateway as gw
from atlas.llm.smoke import WEATHER_TOOL, smoke
from litellm import ModelResponse
from pydantic import BaseModel
from sqlalchemy import text

CONFIG = Path(__file__).parents[2] / "config"
ASK = [{"role": "user", "content": "hi"}]


class Out(BaseModel):
    n: int


def reply(content=None, tool_calls=None):
    return ModelResponse(
        choices=[{"message": {"role": "assistant", "content": content, "tool_calls": tool_calls}}],
        usage={"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100},
    )


@pytest.fixture
def gateway():
    role = {"model": "fake/m", "temperature": 0}
    return gw.Gateway(
        ModelsConfig.model_validate(
            {
                "roles": {
                    "extract": role,
                    "agent": role,
                    "judge": {**role, "tool_mode": "json_actions"},
                },
                "embeddings": {"model": "e", "dim": 384},
                "prices": {"fake/*": {"input": 2.0, "output": 10.0}},
            }
        )
    )


@pytest.fixture
def provider(monkeypatch):
    """Scripted provider: queue replies or exceptions, inspect the requests."""

    class Provider:
        replies: list = []
        requests: list = []

        def __call__(self, **kw):
            self.requests.append(kw)
            r = self.replies.pop(0)
            if isinstance(r, Exception):
                raise r
            return r

    p = Provider()
    p.replies, p.requests = [], []
    monkeypatch.setattr(litellm, "completion", p)
    monkeypatch.setattr(gw.time, "sleep", lambda s: None)
    return p


def test_json_is_validated_and_costed(gateway, provider):
    provider.replies = [reply('```json\n{"n": 3}\n```')]
    r = gateway.complete("extract", ASK, json_schema=Out)
    assert r.data == {"n": 3}
    assert r.cost_usd == pytest.approx(0.003)
    assert "JSON schema" in provider.requests[0]["messages"][0]["content"]


def test_native_schema_is_used_when_supported(gateway, provider, monkeypatch):
    monkeypatch.setattr(litellm, "supports_response_schema", lambda model: True)
    provider.replies = [reply('{"n": 3}')]
    gateway.complete("extract", ASK, json_schema=Out)
    assert provider.requests[0]["response_format"] is Out


def test_invalid_json_gets_one_repair(gateway, provider):
    provider.replies = [reply('{"n": "many"}'), reply('{"n": 4}')]
    r = gateway.complete("extract", ASK, json_schema=Out)
    assert r.data == {"n": 4} and r.input_tokens == 2000
    assert "not valid" in provider.requests[1]["messages"][-1]["content"]

    provider.replies = [reply("no"), reply("still no")]
    with pytest.raises(gw.LLMOutputError):
        gateway.complete("extract", ASK, json_schema=Out)


def test_native_tool_calls(gateway, provider):
    call = {"id": "c1", "type": "function"}
    call["function"] = {"name": "get_weather", "arguments": '{"city": "Paris"}'}
    provider.replies = [reply(tool_calls=[call])]
    r = gateway.complete("agent", ASK, tools=[WEATHER_TOOL])
    assert [(c.id, c.name, c.args) for c in r.tool_calls] == [
        ("c1", "get_weather", {"city": "Paris"})
    ]


def test_json_actions(gateway, provider):
    history = [
        *ASK,
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{"id": "1", "function": {"name": "get_weather", "arguments": "{}"}}],
        },
        {"role": "tool", "tool_call_id": "1", "content": "sunny"},
    ]
    provider.replies = [reply('{"tool": "get_weather", "args": {"city": "Rome"}}')]
    r = gateway.complete("judge", history, tools=[WEATHER_TOOL])
    assert r.text is None and r.tool_calls[0].args == {"city": "Rome"}
    sent = provider.requests[0]
    assert "tools" not in sent
    assert [m["role"] for m in sent["messages"]] == ["system", "user", "assistant", "user"]
    assert json.loads(sent["messages"][2]["content"])["tool"] == "get_weather"

    provider.replies = [reply('{"tool": "made_up", "args": {}}'), reply('{"final": "done"}')]
    r = gateway.complete("judge", ASK, tools=[WEATHER_TOOL])
    assert r.text == "done" and r.tool_calls == []


def test_retries_only_temporary_errors(gateway, provider):
    limit = litellm.RateLimitError("slow down", "fake", "m")
    provider.replies = [limit, limit, reply("ok")]
    assert gateway.complete("agent", ASK).text == "ok"

    provider.replies = [litellm.AuthenticationError("bad key xyz", "fake", "m"), reply("ok")]
    with pytest.raises(gw.LLMUnavailable) as failed:
        gateway.complete("agent", ASK)
    assert len(provider.replies) == 1
    assert "(AuthenticationError)" in str(failed.value) and "xyz" not in str(failed.value)
    assert isinstance(failed.value.__cause__, litellm.AuthenticationError)


@pytest.mark.db
def test_cache_and_trace(test_db, gateway, provider):
    provider.replies = [reply('{"n": 1}')]
    with trace.run("eval") as run:
        first = gateway.complete("extract", ASK, json_schema=Out, cache_key="k")
        second = gateway.complete("extract", ASK, json_schema=Out, cache_key="k")
        assert run.usage().input_tokens == 1000
    assert len(provider.requests) == 1
    assert not first.cache_hit and second.cache_hit
    assert first.data == second.data and second.cost_usd == 0
    with test_db.writer_engine().connect() as c:
        hits = c.execute(text("SELECT cache_hit FROM llm_call ORDER BY id")).scalars().all()
    assert hits == [False, True]


@pytest.mark.llm
@pytest.mark.db
@pytest.mark.skipif(not os.environ.get("ATLAS_SMOKE_MODEL"), reason="ATLAS_SMOKE_MODEL not set")
def test_smoke_on_real_model(test_db):
    model, mode = os.environ["ATLAS_SMOKE_MODEL"], os.environ.get("ATLAS_SMOKE_TOOL_MODE")
    assert smoke(load_all(CONFIG).models, model, mode) == {}

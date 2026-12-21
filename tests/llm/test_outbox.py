import json

import pytest
from atlas.config.models import ModelsConfig
from atlas.llm import gateway as gw
from atlas.llm import outbox
from atlas.llm.gateway import LLMUnavailable
from atlas.settings import get_settings
from pydantic import BaseModel

ASK = [{"role": "system", "content": "be brief"}, {"role": "user", "content": "count"}]


class Out(BaseModel):
    n: int


@pytest.fixture
def gateway(test_db, tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    yield gw.Gateway(
        ModelsConfig.model_validate(
            {
                "roles": {"extract": {"model": "session/test", "temperature": 0}},
                "embeddings": {"model": "e", "dim": 384},
                "prices": {},
            }
        )
    )
    get_settings.cache_clear()


def test_offline_request_is_saved_answered_and_served_from_cache(gateway):
    with pytest.raises(LLMUnavailable, match="outbox"):
        gateway.complete("extract", ASK, json_schema=Out, cache_key="k1")
    [request] = outbox.pending()
    assert request["schema"] == "Out" and request["messages"] == ASK
    rid = request["id"]
    assert (outbox.folder() / f"{rid}.prompt.md").read_text("utf-8").count("be brief") == 1

    (outbox.folder() / f"{rid}.answer.json").write_text(json.dumps({"n": 3}), "utf-8")
    stored, problems = outbox.store({"Out": Out})
    assert (stored, problems) == ([rid], [])
    assert outbox.pending() == [] and list(outbox.folder().iterdir()) == []

    result = gateway.complete("extract", ASK, json_schema=Out, cache_key="k1")
    assert result.cache_hit and result.data == {"n": 3}


def test_bad_answer_is_kept_and_reported(gateway):
    with pytest.raises(LLMUnavailable):
        gateway.complete("extract", ASK, json_schema=Out, cache_key="k2")
    rid = outbox.pending()[0]["id"]
    answer = outbox.folder() / f"{rid}.answer.json"
    answer.write_text('{"n": "many"}', "utf-8")
    stored, problems = outbox.store({"Out": Out})
    assert stored == [] and len(problems) == 1 and answer.exists()
    with pytest.raises(LLMUnavailable):
        gateway.complete("extract", ASK, json_schema=Out, cache_key="k2")


def test_offline_model_needs_a_cache_key(gateway):
    with pytest.raises(LLMUnavailable, match="cache key"):
        gateway.complete("extract", ASK)
    assert outbox.pending() == []

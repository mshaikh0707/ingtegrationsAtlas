import os

import pytest
from atlas.agent import loop
from atlas.agent.loop import ask
from atlas.llm.gateway import LLMOutputError, LLMResult, ToolCall
from atlas.settings import get_settings
from sqlalchemy import text

pytestmark = pytest.mark.db


def call(name, **args):
    return LLMResult(text=None, tool_calls=[ToolCall(id="x", name=name, args=args)], model="m")


@pytest.fixture
def model(seeded, monkeypatch):
    """Scripted model: queue texts, calls or errors; inspect the messages it was sent."""

    class Model:
        replies: list
        sent: list

        def __call__(self, role, messages, **kw):
            self.sent.append([dict(m) for m in messages])
            reply = self.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return LLMResult(text=reply, model="m") if isinstance(reply, str) else reply

    m = Model()
    m.replies, m.sent = [], []
    monkeypatch.setattr(loop.gateway, "complete", m)
    return m


FIND_OKTA = call("find_integrations", product="Okta")


def test_citations_are_numbered_and_described(model):
    model.replies = [FIND_OKTA, "There are 3 [Q1].\n- Okta on Elastic [E10][E999]\n- Again [E10]"]
    r = ask("How many integrations exist for Okta?")
    assert r.answer == "There are 3 [1].\n- Okta on Elastic [2]\n- Again [2]"
    query, source = r.citations
    assert (query.kind, query.url) == ("query", f"/runs/{r.run_id}")
    assert query.quote.startswith("3 found. Elastic: 1")
    assert (source.evidence_id, source.platform, source.line_start) == (10, "Elastic", 10)
    assert source.title == "Okta: unit/file10.yml" and source.quote == "quote 10"
    assert "product: Okta" in model.sent[0][1]["content"]


def test_evidence_without_a_url_links_to_the_local_file(model):
    model.replies = [call("find_integrations", product="Falcon"), "CrowdStrike OAuth exists [E31]."]
    [c] = ask("falcon?").citations
    assert c.url == "/files/splunk_soar/unit/file31.yml#L31-L31"


def test_uncited_answer_gets_one_repair_then_loses_the_claim(model):
    model.replies = [FIND_OKTA, "There are 3.", "There are 3 [Q1]."]
    assert ask("Okta?").answer == "There are 3 [1]."
    assert '"There are 3.": no citation' in model.sent[-1][-1]["content"]

    model.replies = [FIND_OKTA, "There are 9 [Q1].", "There are 3 [Q1]. There are 8 [Q1]."]
    assert ask("Okta?").answer == "There are 3 [1]."


def test_nothing_supported_gives_the_not_covered_answer(model):
    model.replies = [FIND_OKTA, "Okta is great.", "Okta is great."]
    r = ask("Is Okta great?")
    assert r.citations == []
    assert "does not answer this question" in r.answer and "7 integrations" in r.answer


def test_a_failed_model_still_gives_an_answer(model):
    model.replies = [LLMOutputError("garbage")]
    assert "does not answer" in ask("Okta?").answer


def test_none_found_is_kept_and_says_what_is_not_indexed(model):
    model.replies = [
        call("find_integrations", product="Okta", platform="Splunk"),
        "There are no Splunk integrations for Okta [Q1].",
    ]
    r = ask("Is there a Splunk add-on for Okta?")
    assert r.answer.startswith("There are no Splunk integrations for Okta [1].")
    assert "No Splunk integrations have been indexed yet" in r.answer

    model.replies = [call("find_integrations", product="Zyx"), "No idea about Okta.", ""]
    assert ask("Which integrations exist for Zyx?").answer.startswith(
        "No product named 'Zyx' is in the index. [1]"
    )


def test_the_model_is_steered_back_to_the_tools(model):
    model.replies = [
        "There are 3.",  # no tool used
        call("find_integrations"),  # no filter although the question names a product
        call("get_integration", integration_id=7),  # an id no tool returned
        FIND_OKTA,
        FIND_OKTA,  # the same call again ends the search
        "There are 3 [Q1].",
    ]
    assert ask("How many for Okta?").answer == "There are 3 [1]."
    told = [m["content"] for m in model.sent[-1] if m["role"] in ("user", "tool")]
    for part in ("Call a tool first", "names product: Okta", "No tool result has", "already made"):
        assert any(part in t for t in told), part


def test_details_need_the_integration_opened(model):
    model.replies = [
        FIND_OKTA,
        "The endpoints are [E10].",
        call("get_integration", integration_id=1),
        "It calls GET /api/v1/logs [E17].",
    ]
    r = ask("What API endpoints does Okta on Elastic call?")
    assert "/api/v1/logs [1]" in r.answer


def test_mapping_questions_are_steered_to_the_comparison(model):
    model.replies = [
        FIND_OKTA,
        "Okta is mapped [Q1].",  # an answer without the comparison
        call("compare_mappings", product="Okta", source_field="actor.id"),
        "| Field | Elastic | Microsoft Sentinel |\n|---|---|---|\n"
        "| actor.id | user.id | ActorUserId |",
    ]
    r = ask("How does Splunk map Okta's actor.id compared with Sentinel?")
    hint = model.sent[2][-1]["content"]
    assert hint.startswith("The question is about how fields are mapped. Call compare_mappings")
    assert "source_field: actor.id" in model.sent[0][1]["content"]
    assert "| actor.id | user.id | ActorUserId [1] [2] [3] [4] |" in r.answer
    assert "No Datadog or Splunk integrations have been indexed yet." in r.answer
    first = r.citations[0]
    assert first.url == "/files/elastic/okta/data%20stream/pipeline.yml#L5-L6"
    assert first.title == "Okta: data stream/pipeline.yml"


def test_steps_are_limited_and_the_run_is_traced(model, seeded):
    model.replies = [call("resolve", text=f"x{i}") for i in range(10)] + ["Nothing.", "Nothing."]
    r = ask("Which integrations loop?")
    assert model.replies == []
    with seeded.writer_engine().connect() as c:
        row = c.execute(text("SELECT kind, status, counts FROM run")).one()
    assert (row.kind, row.status, row.counts["tools"]) == ("ask", "ok", 10)
    assert r.run_id


def test_off_topic_questions_get_a_fixed_reply_without_the_model(model, seeded):
    r = ask("What is the capital of France?")
    assert r.answer.startswith("I only answer questions about the indexed")
    assert (r.citations, model.sent) == ([], [])
    with seeded.writer_engine().connect() as c:
        assert c.execute(text("SELECT counts FROM run")).scalar()["guard"] == "off_topic"


def test_a_term_is_defined_from_the_glossary_without_the_model(model):
    r = ask("What is SOAR?")
    assert r.answer.startswith("**SOAR**: Security orchestration")
    assert "config/glossary.yaml" in r.answer
    assert model.sent == []


def test_the_model_can_turn_down_a_question_the_rules_let_through(model):
    model.replies = ["OUT_OF_SCOPE"]
    r = ask("Write a poem about Okta.")
    assert r.answer.startswith("I only answer questions about the indexed")
    assert len(model.sent) == 1 and "OUT_OF_SCOPE" in model.sent[0][0]["content"]


def test_a_refusal_of_a_question_on_the_subject_is_questioned_once(model):
    model.replies = ["OUT_OF_SCOPE", FIND_OKTA, "There are 3 [Q1]."]
    assert ask("Which Okta plan do I need for audit logs?").answer == "There are 3 [1]."
    assert "on the subject" in model.sent[1][-1]["content"]
    assert "OUT_OF_SCOPE" not in model.sent[1][0]["content"]

    model.sent.clear()
    model.replies = ["OUT_OF_SCOPE", "OUT_OF_SCOPE"]
    r = ask("Write a poem about Okta logs.")
    assert r.answer.startswith("I only answer questions about the indexed")
    assert len(model.sent) == 2

    # A poem written after all has nothing to cite, so none of it is shown.
    poem = "Okta logs drift by the moon."
    model.replies = ["OUT_OF_SCOPE", FIND_OKTA, poem, poem]
    assert "moon" not in ask("Write a poem about Okta logs.").answer


@pytest.mark.llm
@pytest.mark.skipif(not os.environ.get("ATLAS_TEST_AGENT_ROLE"), reason="ATLAS_TEST_AGENT_ROLE")
@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("How many integrations exist for Okta?", "3"),
        ("Which platforms can isolate a host with CrowdStrike?", "Splunk SOAR"),
        ("Which products have SIEM coverage but no SOAR coverage?", "Cloudflare"),
        ("What version is the Splunk SOAR Okta connector?", "3.0.0"),
        ("What API endpoints does the Elastic Okta integration call?", "/api/v1/logs"),
        ("Is there a Splunk add-on for Okta?", "indexed"),
        ("How does Splunk map Okta's actor.id compared with Sentinel?", "ActorUserId"),
    ],
)
def test_real_model(seeded, monkeypatch, question, expected):
    monkeypatch.setattr(get_settings(), "agent_role", os.environ["ATLAS_TEST_AGENT_ROLE"])
    r = ask(question)
    assert expected in r.answer and r.citations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from atlas.agent.citations import Citation
from atlas.eval import answers
from atlas.eval.answers import Answered, AnswerSet, citation_validity, judge, score
from atlas.eval.gold import Expect, Question
from atlas.llm.gateway import LLMUnavailable
from atlas.trace import RunUsage

INDEXED = "\nIndexed: 80 integrations. Elastic (20), Splunk SOAR (20)."


@pytest.mark.parametrize(
    ("answer", "expect", "right"),
    [
        ("There are 3 integrations [1]: 1 on Elastic.", {"count": 3}, True),
        ("There are three integrations [1].", {"count": 3}, True),
        ("Okta has [2] some.\nThere are 4.", {"count": 3}, False),
        ("Version 3.1.0 on 2020-03-03.", {"count": 3}, False),  # not a count
        ("Elastic and Splunk SOAR do [1].", {"all": ["Elastic", "Splunk SOAR"]}, True),
        ("Elastic does [1].", {"all": ["Elastic", "Splunk SOAR"]}, False),
        ("Elastic does. No integration on Splunk SOAR.", {"all": ["Splunk SOAR"]}, False),
        ("Elastic does. No integration on Splunk SOAR.", {"none": ["Splunk SOAR"]}, True),
        ("Elastic does. Splunk SOAR too.", {"none": ["Splunk SOAR"]}, False),
        ("The field becomes user.identity.", {"all": ["user.id"]}, False),
        ("The field becomes `user.id` [1].", {"all": [["okta.actor.id", "user.id"]]}, True),
        ("Okta: retry logic is not known.", {"all": ["Okta", ["unknown", "not known"]]}, True),
        ('It becomes `user.id` by `iff(id == "unknown", "", id)`.', {"all": ["user.id"]}, True),
        ("It collects metrics.", {"all": ["metric"]}, True),
        ("Nothing matched [1]." + INDEXED, {"all": ["Elastic"]}, False),  # names the index only
        ("", {"all": ["Elastic"]}, False),
        ("The indexed data does not answer this question: “Elastic?”", {"all": ["Elastic"]}, False),
        ("The indexed data does not answer this question: “X?”", {"not_covered": True}, True),
        ("No integrations for product X found [1]." + INDEXED, {"not_covered": True}, True),
        ("Elastic has one [1].", {"not_covered": True}, False),
    ],
)
def test_score(answer, expect, right):
    if set(expect) == {"none"}:
        expect = {**expect, "all": ["Elastic"]}
    assert (score(answer, Expect(**expect)) == "") is right


def question(id, text="How many?"):
    return Question(id=id, group="g", basis="source", question=text, expect=Expect(count=3))


def given(*answers_):
    return AnswerSet(model="m", started_at=datetime.now(UTC), answers=list(answers_))


def test_every_question_counts():
    verdicts = judge(
        [question("a"), question("b"), question("c"), question("d", "Reworded?")],
        given(
            Answered(id="a", question="How many?", answer="There are 3."),
            Answered(id="b", question="How many?", error="no model"),
            Answered(id="d", question="How many?", answer="There are 3."),
        ),
    )
    assert [(v.ok, v.why) for v in verdicts] == [
        (True, ""),
        (False, "failed: no model"),
        (False, "not asked"),
        (False, "not asked"),  # the question changed since it was asked
    ]


def cite(id, evidence_id, line, quote, kind="source"):
    return Citation(
        kind=kind, id=id, evidence_id=evidence_id, title="t", path="unit/a.yml", url="u",
        line_start=line, line_end=line, quote=quote,
    )  # fmt: skip


def test_citations_are_read_again_at_their_lines(tmp_path):
    file = tmp_path / "files" / "s" / "unit" / "a.yml"
    file.parent.mkdir(parents=True)
    file.write_text("first\n  second   line\n" + "x\n" * 9 + "second line\n", encoding="utf-8")
    answered = Answered(
        id="q",
        question="?",
        citations=[
            cite(1, 1, 2, "second line"),
            cite(2, 1, 8, "second line"),  # in the file, at other lines
            cite(3, 2, 2, "second line"),  # evidence that no longer exists
            cite(4, None, None, "3 found", kind="query"),
        ],
    )
    r = citation_validity(given(answered, Answered(id="r", question="?")), {1: "s"}.get, tmp_path)
    assert (r.sources, r.valid, r.queries, r.uncited) == (3, 1, 1, 1)
    assert r.bad == ["q [2]: unit/a.yml:8", "q [3]: unit/a.yml:2"]


def test_run_saves_answers_and_failures(tmp_path, monkeypatch):
    def ask(text):
        if text == "fails":
            raise LLMUnavailable("no model")
        usage = RunUsage(input_tokens=5, output_tokens=2, cost_usd=0, latency_ms=1500)
        return SimpleNamespace(answer="There are 3.", citations=[], run_id="run_1", usage=usage)

    monkeypatch.setattr(answers, "ask", ask)
    path = tmp_path / "answers.json"
    result = answers.run([question("a"), question("b", "fails")], "m", path)
    assert AnswerSet.model_validate_json(path.read_text(encoding="utf-8")) == result
    assert [(a.id, a.latency_ms, a.error) for a in result.answers] == [
        ("a", 1500, None),
        ("b", 0, "no model"),
    ]

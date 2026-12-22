from datetime import UTC, datetime
from pathlib import Path

import pytest
from atlas.config.loader import get_config
from atlas.eval import gold, report
from atlas.eval.answers import Answered, AnswerSet
from atlas.settings import get_settings
from sqlalchemy import text

EVAL = Path(__file__).parents[2] / "eval"


def test_the_label_files_are_valid():
    labels = gold.load_integrations(EVAL, get_config())
    assert len({(g.source_id, g.unit_key) for g in labels}) == len(labels) == 20
    assert len(gold.load_questions(EVAL).questions) == 50
    assert gold.load_names(EVAL).names


def test_a_bad_label_names_its_file(tmp_path):
    with pytest.raises(gold.GoldError, match="No labels"):
        gold.load_integrations(tmp_path, get_config())
    (tmp_path / "questions.yaml").write_text(
        "status: draft\nquestions: [{id: a, group: g, basis: source, question: q, expect: {}}]"
    )
    with pytest.raises(gold.GoldError, match=r"questions\.yaml"):
        gold.load_questions(tmp_path)


def test_latency_uses_nearest_rank_and_skips_failures():
    times = [Answered(id=str(n), question="?", latency_ms=n * 1000) for n in range(1, 21)]
    failed = Answered(id="x", question="?", error="no model")
    given = AnswerSet(model="m", started_at=datetime.now(UTC), answers=[*times, failed])
    assert report.latency(given) == (10.5, 19.0)


@pytest.mark.db
def test_report_scores_the_saved_answers(seeded, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)
    files = {
        "gold/extraction/a.json": '{"source_id": "elastic", "unit_key": "okta", '
        '"status": "draft", "version": {"value": "3.1.0", "at": "m:1"}}',
        "gold/products.json": '{"status": "checked", "names": [{"source_id": "elastic", '
        '"unit_key": "okta", "raw_name": "okta", "product": "Okta"}]}',
        "questions.yaml": "status: draft\nquestions:\n"
        "- {id: a, group: g, basis: source, question: 'How many?', expect: {count: 3}}\n",
    }
    for name, content in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(content, encoding="utf-8")
    with seeded.writer_engine().begin() as c:
        c.execute(text("INSERT INTO run (id, kind) VALUES ('r', 'ask')"))
        c.execute(
            text(
                "INSERT INTO llm_call (run_id, role, model, prompt, response, input_tokens, "
                "output_tokens, cost_usd) VALUES "
                "('r', 'agent', 'm', '\"12345678\"', NULL, 4, 1, 0.5),"
                " ('r', 'extract', 'session/x', '\"12345678\"', NULL, 0, 0, 0)"
            )
        )
    before = report.render(report.evaluate(ask_questions=False, folder=tmp_path))
    assert "Not run yet" in before and "draft, not yet checked" in before
    assert "| agent | m | 1 | 1 | 4 | 1 | 5 | $0.5000 |" in before
    assert "| extract | session/x | 1 | 1 | not reported | not reported | about 5 |" in before

    answered = Answered(id="a", question="How many?", answer="There are 3.", latency_ms=2000)
    given = AnswerSet(model="m", started_at=datetime.now(UTC), answers=[answered])
    (tmp_path / "answers.json").write_text(given.model_dump_json(), encoding="utf-8")
    after = report.render(report.evaluate(ask_questions=False, folder=tmp_path))
    assert "| **All** | 1/1 | 100.0% |" in after and "median 2.0 s" in after

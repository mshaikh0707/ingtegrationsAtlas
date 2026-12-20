import pytest
from atlas import trace
from sqlalchemy import text

pytestmark = pytest.mark.db


def call(**kw):
    trace.llm_call(role="agent", model="m", prompt=[], response=None, **kw)


def fetch_run(db, run_id):
    with db.writer_engine().connect() as c:
        return c.execute(text("SELECT * FROM run WHERE id = :i"), {"i": run_id}).mappings().one()


def test_totals_and_order(test_db):
    with trace.run("ask", {"question": "q"}) as outer:
        call(input_tokens=10, output_tokens=2, cost_usd=0.01)
        with trace.run("eval") as inner:
            call(input_tokens=100, output_tokens=1)
        call(input_tokens=5, output_tokens=3, cost_usd=0.02)
        assert trace.tool_call(tool="resolve", args={"text": "x"}, evidence_ids=[7]) == 1
        assert trace.tool_call(tool="sql", args={}) == 2
        assert outer.usage().input_tokens == 15
        outer.counts = {"new": 1}
    assert trace.current() is None
    row = fetch_run(test_db, outer.id)
    assert (row["input_tokens"], row["output_tokens"], float(row["cost_usd"])) == (15, 5, 0.03)
    assert row["status"] == "ok" and row["ended_at"] and row["latency_ms"] >= 0
    assert row["counts"] == {"new": 1} and row["input"] == {"question": "q"}
    assert fetch_run(test_db, inner.id)["input_tokens"] == 100


def test_exception_marks_run_failed(test_db):
    with pytest.raises(ValueError), trace.run("ask") as r:
        call(input_tokens=4)
        raise ValueError("boom")
    row = fetch_run(test_db, r.id)
    assert row["status"] == "failed" and row["error"] == "ValueError: boom"
    assert row["input_tokens"] == 4

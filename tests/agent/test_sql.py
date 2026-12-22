"""The check on queries the model writes. No database: a refused query never reaches it."""

import re

import pytest
from atlas.agent.sql import QueryRefused, check

VIEWS = {"v_integration", "v_use_case"}


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        ("DELETE FROM integration", "Only SELECT"),
        ("WITH x AS (DELETE FROM integration RETURNING *) SELECT * FROM x", "Only SELECT"),
        ("SELECT * INTO copy FROM v_integration", "Only SELECT"),
        ("SELECT * FROM v_integration FOR UPDATE", "Only SELECT"),
        ("SET statement_timeout = 0", "Only SELECT"),
        ("EXPLAIN SELECT 1", "Only SELECT"),
        ("SELECT 1 FROM v_integration; SELECT 2 FROM v_integration", "exactly one"),
        ("SELECT * FROM evidence", "'evidence' is not a view"),
        ("SELECT * FROM integration", "'integration' is not a view"),
        ("SELECT * FROM pg_catalog.pg_roles", "is not a view"),
        ("SELECT * FROM other.v_integration", "is not a view"),
        ("SELECT * FROM generate_series(1, 9)", "is not a view"),
        ("SELECT 1", "at least one view"),
        ("SELECT pg_advisory_lock(1) FROM v_integration", "PG_ADVISORY_LOCK is not allowed"),
        ("SELECT set_config('a', 'b', false) FROM v_integration", "SET_CONFIG is not allowed"),
        ("SELECT repeat('x', 9) FROM v_integration", "REPEAT is not allowed"),
        ("SELECT version() FROM v_integration", "not allowed"),
        ("WITH RECURSIVE x AS (SELECT 1 FROM v_integration) SELECT * FROM x", "RECURSIVE"),
        ("SELECT count(*) AS evidence_id FROM v_integration", "own evidence id"),
        ("SELECT evidence_id + 1 AS evidence_id FROM v_integration", "own evidence id"),
        ("SELECT * FROM v_integration, (VALUES (14)) AS t(evidence_id)", "own evidence id"),
        ("SELEC name FRM x", "could not be parsed"),
        ("SELECT (name FROM v_integration", "could not be parsed"),
    ],
)
def test_sql_refuses_everything_but_a_select_over_the_views(sql, message):
    with pytest.raises(QueryRefused, match=re.escape(message)):
        check(sql, VIEWS)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 'Okta' = ANY(products), field_evidence->>'version' FROM v_integration",
        "SELECT date_trunc('month', date_added), count(DISTINCT use_case_id) FILTER "
        "(WHERE action IS NOT NULL) FROM public.v_use_case GROUP BY 1",
        "WITH x AS (SELECT platform, min(evidence_id) AS evidence_id FROM v_integration "
        "GROUP BY 1) SELECT * FROM x",
        "SELECT string_agg(name, ', ' ORDER BY name), round(avg(1), 2) FROM V_Integration",
        "SELECT name, row_number() OVER (PARTITION BY platform ORDER BY name) FROM v_integration",
    ],
)
def test_ordinary_queries_may_run(sql):
    assert check(sql, VIEWS)[1] is True


def test_what_runs_is_written_from_what_was_checked():
    query, _ = check("SELECT name -- a comment\nFROM v_integration;", VIEWS)
    assert query == "SELECT name FROM v_integration"

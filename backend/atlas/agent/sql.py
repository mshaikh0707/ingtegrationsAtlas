"""Check a query the model wrote before it runs: one SELECT, over the views, with known functions.

The database role can only read the views as well. This check also stops what that role could still
do, such as taking a lock, and what would make a citation point at the wrong source.
"""

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

EVIDENCE = ("evidence_id", "evidence_ids")

# By sqlglot's name. A function that is not here is refused, whatever it does.
FUNCTIONS = set(
    """
    AND OR CASE IF CAST COALESCE NULLIF GREATEST LEAST EXISTS
    COUNT SUM AVG MIN MAX ARRAY_AGG GROUP_CONCAT LOGICAL_OR LOGICAL_AND
    ROW_NUMBER RANK DENSE_RANK LAG LEAD FIRST_VALUE LAST_VALUE
    LOWER UPPER INITCAP TRIM LENGTH SUBSTRING REPLACE CONCAT CONCAT_WS SPLIT_PART STR_POSITION
    REGEXP_LIKE REGEXP_I_LIKE STARTS_WITH
    ABS ROUND FLOOR CEIL
    CURRENT_DATE CURRENT_TIMESTAMP EXTRACT TIMESTAMP_TRUNC DATE TO_CHAR AGE
    ARRAY UNNEST ARRAY_SIZE ARRAY_TO_STRING ARRAY_CONTAINS_ALL ARRAY_OVERLAPS CARDINALITY
    JSON_EXTRACT JSON_EXTRACT_SCALAR JSONB_OBJECT_KEYS
    """.split()
)
WRITES = (exp.DML, exp.DDL, exp.Into, exp.Lock, exp.Command)


class QueryRefused(Exception):
    """The query may not run; the message says what to change."""


def is_evidence(name: str) -> bool:
    return name.lower().endswith(EVIDENCE)


def _keeps_ids(e: exp.Expression) -> bool:
    """Whether an expression only passes on evidence ids from a view, one or several."""
    if isinstance(e, exp.Column):
        return is_evidence(e.name)
    if isinstance(e, exp.Distinct):
        return all(_keeps_ids(x) for x in e.expressions)
    if isinstance(e, exp.Paren | exp.Min | exp.Max | exp.ArrayAgg | exp.Order | exp.Filter):
        return _keeps_ids(e.this)
    return False


def check(query: str, views: set[str]) -> tuple[str, bool]:
    """The query to run, and whether its evidence id columns can be cited.

    What runs is written from the parsed query, so it is exactly what was checked.
    """
    try:
        found = [t for t in sqlglot.parse(query, read="postgres") if t is not None]
    except SqlglotError as e:
        raise QueryRefused(f"The query could not be parsed: {str(e).splitlines()[0]}") from e
    if len(found) != 1:
        raise QueryRefused("Send exactly one SELECT statement.")
    tree = found[0]
    if not isinstance(tree, exp.Select | exp.SetOperation) or tree.find(*WRITES):
        raise QueryRefused("Only SELECT is allowed: nothing can be written, locked or created.")
    if any(w.args.get("recursive") for w in tree.find_all(exp.With)):
        raise QueryRefused("WITH RECURSIVE is not allowed.")

    ctes = {c.alias.lower() for c in tree.find_all(exp.CTE)}
    tables = list(tree.find_all(exp.Table))
    listed = ", ".join(sorted(views))
    for t in tables:
        name = t.name.lower()
        if t.catalog or t.db.lower() not in ("", "public"):
            raise QueryRefused(f"'{t.sql('postgres')}' is not a view. Views: {listed}.")
        if name not in views and (t.db or name not in ctes):
            raise QueryRefused(f"'{t.name or t.sql('postgres')}' is not a view. Views: {listed}.")
    if not any(t.name.lower() in views for t in tables):
        raise QueryRefused(f"Read from at least one view. Views: {listed}.")

    for f in tree.find_all(exp.Func):
        name = f.name if isinstance(f, exp.Anonymous) else f.sql_name()
        if name.upper() not in FUNCTIONS:
            raise QueryRefused(f"The function {name.upper()} is not allowed.")

    # A number of any other kind under this name would be cited as a source.
    renamed = [a for a in tree.find_all(exp.Alias) if is_evidence(a.alias)]
    columns = [c for a in tree.find_all(exp.TableAlias) for c in a.columns]
    if any(not _keeps_ids(a.this) for a in renamed) or any(is_evidence(c.name) for c in columns):
        raise QueryRefused(
            "Only a view's own evidence id can be named evidence_id: use evidence_id, "
            "min(evidence_id) AS evidence_id or array_agg(evidence_id) AS evidence_ids."
        )
    # The parts of a UNION share column names, whatever each part puts there.
    return tree.sql("postgres", comments=False), tree.find(exp.SetOperation) is None

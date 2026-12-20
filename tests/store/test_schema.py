from pathlib import Path

import pytest
from alembic import command
from atlas.config.loader import load_all
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError

pytestmark = pytest.mark.db
CONFIG = Path(__file__).parents[2] / "config"


def test_agent_can_read_views_only(test_db):
    with test_db.agent_engine().connect() as c:
        assert c.execute(text("SELECT count(*) FROM v_integration")).scalar() == 0
    for sql in (
        "INSERT INTO integration (source_id) VALUES ('x')",
        "SELECT * FROM run",
        "SELECT * FROM integration",
    ):
        with test_db.agent_engine().connect() as c, pytest.raises(ProgrammingError, match="denied"):
            c.execute(text(sql))


def test_agent_queries_time_out(test_db):
    with test_db.agent_engine().connect() as c:
        assert c.execute(text("SHOW statement_timeout")).scalar() == "5s"
        c.execute(text("SET statement_timeout = '50ms'"))
        with pytest.raises(DBAPIError, match="statement timeout"):
            c.execute(text("SELECT pg_sleep(1)"))


def test_views_yaml_describes_every_column(test_db):
    with test_db.writer_engine().connect() as c:
        rows = c.execute(
            text(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name LIKE 'v\\_%'"
            )
        ).all()
    actual: dict[str, set[str]] = {}
    for view, column in rows:
        actual.setdefault(view, set()).add(column)
    documented = {name: set(v.columns) for name, v in load_all(CONFIG).views.items()}
    assert documented == actual


def test_views_join_facts(test_db):
    with test_db.writer_engine().begin() as c:
        c.execute(
            text("""
            INSERT INTO source (id, platform, default_categories, fetch_mode, location,
                                profile_hash)
              VALUES ('s', 'P', '{SIEM}', 'git', 'x', 'h');
            INSERT INTO evidence (id, source_id, path, line_start, line_end,
                                  commit_or_version, quote)
              VALUES (1, 's', 'f', 1, 2, 'c', 'q');
            INSERT INTO integration (id, source_id, unit_key, name, raw_name, layer, path,
                                     commit_or_version, fingerprint, evidence_id)
              VALUES (1, 's', 'u', 'Suite', 'Suite', 'deep', 'u', 'c', 'f', 1);
            INSERT INTO product (id, canonical_name) VALUES (1, 'A'), (2, 'B');
            INSERT INTO integration_product (integration_id, product_id) VALUES (1, 1), (1, 2);
            INSERT INTO use_case (integration_id, raw_name, type, category, via, evidence_id)
              VALUES (1, 'logs', 'log_ingestion', 'SIEM', 'rule', 1);
            """)
        )
    with test_db.agent_engine().connect() as c:
        assert c.execute(text("SELECT products FROM v_integration")).scalar() == ["A", "B"]
        rows = c.execute(text("SELECT product, use_cases, evidence_id FROM v_coverage ORDER BY 1"))
        assert rows.all() == [("A", 1, 1), ("B", 1, 1)]


def test_downgrade_and_upgrade(test_db, alembic_config):
    test_db.writer_engine().dispose()
    test_db.agent_engine().dispose()
    command.downgrade(alembic_config, "base")
    with test_db.writer_engine().connect() as c:
        left = c.execute(text("SELECT count(*) FROM pg_tables WHERE schemaname='public'")).scalar()
    command.upgrade(alembic_config, "head")
    assert left == 1  # alembic_version

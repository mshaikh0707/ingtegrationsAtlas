import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).parents[1]
# Sessions running at the same time each need a database of their own.
TEST_DB = os.environ.get("ATLAS_TEST_DB", "atlas_test")
assert TEST_DB.isidentifier() and TEST_DB.startswith("atlas_test")
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")  # no network at import

from atlas.settings import get_settings  # noqa: E402
from atlas.store import db  # noqa: E402


@pytest.fixture(scope="session")
def test_urls() -> tuple[str, str]:
    s = get_settings()
    writer = make_url(s.database_url).set(database=TEST_DB)
    agent = make_url(s.agent_database_url).set(database=TEST_DB)
    return writer.render_as_string(False), agent.render_as_string(False)


@pytest.fixture(scope="session")
def alembic_config(test_urls):
    from alembic.config import Config

    admin = create_engine(get_settings().database_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))
        c.execute(text(f"CREATE DATABASE {TEST_DB}"))
    admin.dispose()
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.attributes["url"] = test_urls[0]
    return cfg


@pytest.fixture(scope="session")
def migrated(alembic_config):
    from alembic import command

    command.upgrade(alembic_config, "head")


@pytest.fixture
def test_db(migrated, test_urls, monkeypatch):
    """Point both engines at an empty, migrated atlas_test."""
    monkeypatch.setattr(get_settings(), "database_url", test_urls[0])
    monkeypatch.setattr(get_settings(), "agent_database_url", test_urls[1])
    db.writer_engine.cache_clear()
    db.agent_engine.cache_clear()
    with db.writer_engine().begin() as c:
        c.execute(text("TRUNCATE source, product, run, llm_cache CASCADE"))
    yield db
    db.writer_engine().dispose()
    db.agent_engine().dispose()
    db.writer_engine.cache_clear()
    db.agent_engine.cache_clear()


SEED = ROOT / "tests" / "fixtures" / "seed.sql"


@pytest.fixture
def seeded(test_db):
    """test_db with three products on three platforms (tests/fixtures/seed.sql)."""
    with test_db.writer_engine().begin() as c:
        c.exec_driver_sql(SEED.read_text("utf-8"))
    return test_db

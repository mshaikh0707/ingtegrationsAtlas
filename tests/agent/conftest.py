from pathlib import Path

import pytest

SEED = Path(__file__).parents[1] / "fixtures" / "seed.sql"


@pytest.fixture
def seeded(test_db):
    with test_db.writer_engine().begin() as c:
        c.exec_driver_sql(SEED.read_text("utf-8"))
    return test_db

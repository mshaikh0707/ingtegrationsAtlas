"""Tables, agent views and the read-only agent role (plan.md section 5)."""

from pathlib import Path

import atlas.store
from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

TABLES_SQL = Path(__file__).with_name("0001_tables.sql")
VIEWS_SQL = Path(atlas.store.__file__).with_name("views.sql")

VIEWS = (
    "v_chronology, v_integration, v_use_case, v_endpoint, v_field_mapping, v_permission, "
    "v_licence, v_coverage, v_priority, v_change"
)
TABLES = (
    "tool_call, llm_call, run, llm_cache, chunk, integration_change, priority_score, "
    "licence_requirement, licence_feature, licence_tier, permission, error_handling, "
    "field_mapping, use_case_endpoint, api_endpoint, use_case, integration_product, "
    "product_alias, product, integration, evidence, source"
)


def upgrade() -> None:
    bind = op.get_bind()
    for path in (TABLES_SQL, VIEWS_SQL):
        bind.exec_driver_sql(path.read_text(encoding="utf-8"))


def downgrade() -> None:
    # The role stays: it is shared by every database on the server (atlas and atlas_test).
    op.execute("DROP OWNED BY atlas_agent")
    op.execute(f"DROP VIEW {VIEWS}")
    op.execute(f"DROP TABLE {TABLES}")

"""Let the agent look up product names: v_alias."""

from alembic import op

revision = "0004_alias_view"
down_revision = "0003_field_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE VIEW v_alias AS SELECT a.alias_norm AS alias, p.canonical_name AS product, "
        "p.is_focus, a.method FROM product_alias a JOIN product p ON p.id = a.product_id"
    )
    op.execute("GRANT SELECT ON v_alias TO atlas_agent")


def downgrade() -> None:
    op.execute("DROP VIEW v_alias")

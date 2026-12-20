"""Evidence for each descriptive field of an integration: {field: evidence id}."""

from alembic import op

revision = "0003_field_evidence"
down_revision = "0002_indexes"
branch_labels = None
depends_on = None

VIEW = """
CREATE VIEW v_integration AS
SELECT i.id AS integration_id, s.platform, i.source_id, i.name, i.version, i.layer, i.url,
       i.categories, i.publisher,
       COALESCE(array_agg(DISTINCT p.canonical_name) FILTER (WHERE p.id IS NOT NULL), '{{}}')
         AS products,
       i.evidence_id{extra}
FROM integration i JOIN source s ON s.id = i.source_id
LEFT JOIN integration_product ip ON ip.integration_id = i.id
LEFT JOIN product p ON p.id = ip.product_id
WHERE i.status = 'ok'
GROUP BY i.id, s.platform
"""


def _replace_view(extra: str) -> None:
    op.execute("DROP VIEW v_integration")
    op.execute(VIEW.format(extra=extra))
    op.execute("GRANT SELECT ON v_integration TO atlas_agent")


def upgrade() -> None:
    op.execute("ALTER TABLE integration ADD field_evidence JSONB NOT NULL DEFAULT '{}'")
    _replace_view(", i.field_evidence")


def downgrade() -> None:
    _replace_view("")
    op.execute("ALTER TABLE integration DROP field_evidence")

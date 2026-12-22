"""Licence statements in integration docs, and requirements based on them (plan.md section 5.1)."""

from alembic import op

revision = "0009_licence_note"
down_revision = "0008_licence_view"
branch_labels = None
depends_on = None

VIEW = """
CREATE VIEW v_licence_note AS
SELECT n.id AS note_id, n.integration_id, s.platform, i.name AS integration,
       p.canonical_name AS product, u.raw_name AS use_case, u.type, u.action, n.statement,
       n.tier, n.access, n.via, n.evidence_id
FROM licence_note n JOIN integration i ON i.id = n.integration_id AND i.status = 'ok'
JOIN source s ON s.id = i.source_id
LEFT JOIN use_case u ON u.id = n.use_case_id
LEFT JOIN integration_product ip ON ip.integration_id = i.id
LEFT JOIN product p ON p.id = ip.product_id
"""


def _basis(values: str) -> None:
    op.execute("ALTER TABLE licence_requirement DROP CONSTRAINT licence_requirement_basis_check")
    op.execute(
        "ALTER TABLE licence_requirement ADD CONSTRAINT licence_requirement_basis_check "
        f"CHECK (basis IN ({values}))"
    )


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE licence_note (
          id BIGSERIAL PRIMARY KEY,
          integration_id BIGINT NOT NULL REFERENCES integration(id) ON DELETE CASCADE,
          use_case_id BIGINT REFERENCES use_case(id) ON DELETE SET NULL,
          statement TEXT NOT NULL, tier TEXT, access TEXT NOT NULL, via TEXT NOT NULL,
          evidence_id BIGINT REFERENCES evidence(id))
        """
    )
    op.execute("CREATE INDEX ix_licence_note_integration_id ON licence_note (integration_id)")
    op.execute("CREATE INDEX ix_licence_note_evidence_id ON licence_note (evidence_id)")
    op.execute(VIEW)
    op.execute("GRANT SELECT ON v_licence_note TO atlas_agent")
    _basis("'scope_match', 'doc_statement', 'connector_doc', 'unknown'")


def downgrade() -> None:
    op.execute("DELETE FROM licence_requirement WHERE basis = 'connector_doc'")
    _basis("'scope_match', 'doc_statement', 'unknown'")
    op.execute("DROP VIEW v_licence_note")
    op.execute("DROP TABLE licence_note")

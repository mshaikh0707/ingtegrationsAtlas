"""The evidence for when a use case first appeared: its changelog lines (plan.md section 6.9)."""

from alembic import op

revision = "0007_use_case_date_evidence"
down_revision = "0006_deep_selection"
branch_labels = None
depends_on = None

USE_CASE = """
SELECT u.id AS use_case_id, u.integration_id, s.platform, i.name AS integration,
       p.canonical_name AS product, u.raw_name, u.name, u.type, u.action, u.category,
       u.data_objects, u.version_added, u.date_added, u.date_source, i.layer, u.evidence_id{extra}
FROM use_case u JOIN integration i ON i.id = u.integration_id AND i.status = 'ok'
JOIN source s ON s.id = i.source_id
LEFT JOIN integration_product ip ON ip.integration_id = i.id
LEFT JOIN product p ON p.id = ip.product_id
"""
CHRONOLOGY = """
SELECT product, platform, integration, raw_name, name, type, action, category,
       version_added, date_added, date_source, evidence_id{extra}
FROM v_use_case ORDER BY product, platform, date_added NULLS LAST, version_added
"""


def upgrade() -> None:
    op.execute("ALTER TABLE use_case ADD date_evidence_id BIGINT REFERENCES evidence(id)")
    op.execute("CREATE INDEX ix_use_case_date_evidence_id ON use_case (date_evidence_id)")
    # New columns go last, so the views can be replaced in place.
    op.execute(
        f"CREATE OR REPLACE VIEW v_use_case AS {USE_CASE.format(extra=', u.date_evidence_id')}"
    )
    op.execute(
        f"CREATE OR REPLACE VIEW v_chronology AS {CHRONOLOGY.format(extra=', date_evidence_id')}"
    )


def downgrade() -> None:
    op.execute("DROP VIEW v_chronology")
    op.execute("DROP VIEW v_use_case")
    op.execute(f"CREATE VIEW v_use_case AS {USE_CASE.format(extra='')}")
    op.execute(f"CREATE VIEW v_chronology AS {CHRONOLOGY.format(extra='')}")
    op.execute("GRANT SELECT ON v_use_case, v_chronology TO atlas_agent")
    op.execute("ALTER TABLE use_case DROP date_evidence_id")

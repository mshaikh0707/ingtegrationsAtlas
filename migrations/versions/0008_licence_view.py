"""v_licence shows tiers, and each requirement's basis and notes (plan.md section 5.2)."""

from alembic import op

revision = "0008_licence_view"
down_revision = "0007_use_case_date_evidence"
branch_labels = None
depends_on = None

# A UNION's columns cannot be appended to in place, so the view is dropped and made again.
NEW = """
CREATE VIEW v_licence AS
SELECT p.canonical_name AS product, 'feature' AS kind, lf.feature AS name,
       lf.free_trial, lf.nfr, lf.licensed, t.tier_name AS min_tier, NULL::text AS use_case_type,
       NULL::text AS access, lf.evidence_id,
       NULL::text AS action, NULL::text AS basis, NULL::text AS notes, t.kind AS tier_kind,
       t.rank AS tier_rank
FROM licence_feature lf JOIN product p ON p.id = lf.product_id
LEFT JOIN licence_tier t ON t.id = lf.min_tier_id
UNION ALL
SELECT p.canonical_name, 'requirement', COALESCE(lr.action, lr.use_case_type),
       NULL, NULL, NULL, t.tier_name, lr.use_case_type, lr.access, lr.evidence_id,
       lr.action, lr.basis, lr.notes, t.kind, t.rank
FROM licence_requirement lr JOIN product p ON p.id = lr.product_id
LEFT JOIN licence_tier t ON t.id = lr.tier_id
UNION ALL
SELECT p.canonical_name, 'tier', t.tier_name, NULL, NULL, NULL, t.tier_name, NULL, NULL,
       t.evidence_id, NULL, NULL, NULL, t.kind, t.rank
FROM licence_tier t JOIN product p ON p.id = t.product_id
"""
OLD = """
CREATE VIEW v_licence AS
SELECT p.canonical_name AS product, 'feature' AS kind, lf.feature AS name,
       lf.free_trial, lf.nfr, lf.licensed, t.tier_name AS min_tier, NULL::text AS use_case_type,
       NULL::text AS access, lf.evidence_id
FROM licence_feature lf JOIN product p ON p.id = lf.product_id
LEFT JOIN licence_tier t ON t.id = lf.min_tier_id
UNION ALL
SELECT p.canonical_name, 'requirement', COALESCE(lr.action, lr.use_case_type),
       NULL, NULL, NULL, t.tier_name, lr.use_case_type, lr.access, lr.evidence_id
FROM licence_requirement lr JOIN product p ON p.id = lr.product_id
LEFT JOIN licence_tier t ON t.id = lr.tier_id
"""


def _replace(sql: str) -> None:
    op.execute("DROP VIEW v_licence")
    op.execute(sql)
    op.execute("GRANT SELECT ON v_licence TO atlas_agent")


def upgrade() -> None:
    _replace(NEW)


def downgrade() -> None:
    _replace(OLD)

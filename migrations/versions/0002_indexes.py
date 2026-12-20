"""Product name hints per integration, and indexes for replacing an integration's facts."""

from alembic import op

revision = "0002_indexes"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

INDEXES = [
    ("field_mapping", "integration_id"),
    ("field_mapping", "use_case_id"),
    ("permission", "integration_id"),
    ("permission", "use_case_id"),
    ("chunk", "integration_id"),
    ("integration_change", "integration_id"),
    ("integration_product", "product_id"),
    ("use_case_endpoint", "endpoint_id"),
    ("integration", "evidence_id"),
    ("use_case", "evidence_id"),
    ("api_endpoint", "evidence_id"),
    ("field_mapping", "evidence_id"),
    ("error_handling", "evidence_id"),
    ("permission", "evidence_id"),
    ("chunk", "evidence_id"),
    ("licence_tier", "evidence_id"),
    ("licence_feature", "evidence_id"),
    ("licence_requirement", "evidence_id"),
]


def upgrade() -> None:
    op.execute("ALTER TABLE integration ADD product_hints TEXT[] NOT NULL DEFAULT '{}'")
    for table, column in INDEXES:
        op.create_index(f"ix_{table}_{column}", table, [column])


def downgrade() -> None:
    for table, column in INDEXES:
        op.drop_index(f"ix_{table}_{column}", table)
    op.execute("ALTER TABLE integration DROP product_hints")

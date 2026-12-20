"""Which integration a mapping or permission belongs to, and when each tool call ran."""

from alembic import op

revision = "0005_mapping_owner_call_time"
down_revision = "0004_alias_view"
branch_labels = None
depends_on = None

JOINS = """
JOIN integration i ON i.id = {alias}.integration_id AND i.status = 'ok'
JOIN source s ON s.id = i.source_id
LEFT JOIN integration_product ip ON ip.integration_id = i.id
LEFT JOIN product p ON p.id = ip.product_id
LEFT JOIN use_case u ON u.id = {alias}.use_case_id
"""
VIEWS = {
    "v_field_mapping": (
        "SELECT f.id AS mapping_id, s.platform, i.name AS integration, "
        "p.canonical_name AS product, f.source_field, f.target_field, f.target_schema, "
        "f.transform, u.raw_name AS use_case, f.evidence_id{extra} FROM field_mapping f"
        + JOINS.format(alias="f")
    ),
    "v_permission": (
        "SELECT pm.id AS permission_id, s.platform, i.name AS integration, "
        "p.canonical_name AS product, u.raw_name AS use_case, pm.scope_or_role, "
        "pm.evidence_id{extra} FROM permission pm" + JOINS.format(alias="pm")
    ),
}


def _replace_views(extra: str) -> None:
    for name, sql in VIEWS.items():
        op.execute(f"DROP VIEW {name}")
        op.execute(f"CREATE VIEW {name} AS {sql.format(extra=extra)}")
        op.execute(f"GRANT SELECT ON {name} TO atlas_agent")


def upgrade() -> None:
    _replace_views(", i.id AS integration_id")
    # Calls made before this column existed keep no time, rather than a wrong one.
    op.execute("ALTER TABLE tool_call ADD at TIMESTAMPTZ")
    op.execute("ALTER TABLE tool_call ALTER at SET DEFAULT now()")


def downgrade() -> None:
    op.execute("ALTER TABLE tool_call DROP at")
    _replace_views("")

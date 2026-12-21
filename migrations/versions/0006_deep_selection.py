"""Integrations a person chose to have read in full by a model, and how that went."""

from alembic import op

revision = "0006_deep_selection"
down_revision = "0005_mapping_owner_call_time"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Keyed like integration, so a choice survives the integration being stored again.
    op.execute(
        "CREATE TABLE deep_selection ("
        " source_id TEXT NOT NULL REFERENCES source(id),"
        " unit_key TEXT NOT NULL,"
        " selected_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
        " parsed_at TIMESTAMPTZ,"  # the last deep read that finished, with or without findings
        " last_error TEXT,"  # why the last deep read did not happen, if it did not
        " last_counts JSONB,"  # what that read added and dropped
        " PRIMARY KEY (source_id, unit_key))"
    )


def downgrade() -> None:
    op.execute("DROP TABLE deep_selection")

"""Add monotonic target revisions, structured confirmation target bindings, and stateful import previews."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_finality_revisions_and_bindings"
down_revision = "0003_aegis_confirmations_and_sessions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for tbl in ("tasks", "reminders", "calendar_events"):
        op.add_column(
            tbl,
            sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        )

    op.add_column(
        "confirmation_proposals",
        sa.Column("target_binding_json", sa.Text(), nullable=True),
    )

    op.create_table(
        "import_previews",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("session_scope", sa.String(length=64), nullable=False),
        sa.Column("preview_hash", sa.String(length=64), nullable=False),
        sa.Column("replace_existing", sa.Boolean(), nullable=True),
        sa.Column("db_state_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at_utc", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_import_previews_session_scope", "import_previews", ["session_scope"])
    op.create_index("ix_import_previews_preview_hash", "import_previews", ["preview_hash"])
    op.create_index("ix_import_previews_status", "import_previews", ["status"])


def downgrade() -> None:
    op.drop_index("ix_import_previews_status", table_name="import_previews")
    op.drop_index("ix_import_previews_preview_hash", table_name="import_previews")
    op.drop_index("ix_import_previews_session_scope", table_name="import_previews")
    op.drop_table("import_previews")

    with op.batch_alter_table("confirmation_proposals") as batch_op:
        batch_op.drop_column("target_binding_json")

    for tbl in ("calendar_events", "reminders", "tasks"):
        with op.batch_alter_table(tbl) as batch_op:
            batch_op.drop_column("revision")

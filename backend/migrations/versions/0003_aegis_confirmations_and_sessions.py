"""Aegis durable demo sessions and server-controlled confirmation proposals.

Revision ID: 0003_aegis_confirmations_and_sessions
Revises: 0002_omega_enhancements
Create Date: 2026-11-28
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_aegis_confirmations_and_sessions"
down_revision = "0002_omega_enhancements"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "demo_sessions",
        sa.Column("sid", sa.String(length=64), nullable=False),
        sa.Column("token_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at_utc", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("sid"),
    )
    op.create_index("ix_demo_sessions_token_fingerprint", "demo_sessions", ["token_fingerprint"])

    op.create_table(
        "confirmation_proposals",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("session_scope", sa.String(length=64), nullable=False),
        sa.Column("operation_type", sa.String(length=32), nullable=False),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("plan_id", sa.String(length=32), nullable=True),
        sa.Column("plan_version", sa.Integer(), nullable=True),
        sa.Column("target_action_ids_json", sa.Text(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("action_params_hashes_json", sa.Text(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("target_record_id", sa.String(length=64), nullable=True),
        sa.Column("expected_record_revision", sa.String(length=64), nullable=True),
        sa.Column("cancel_linked_reminders", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("summary_en", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("summary_hi", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("status", sa.String(length=24), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at_utc", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["plan_id"], ["plans.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_confirmation_proposals_session_scope", "confirmation_proposals", ["session_scope"])
    op.create_index("ix_confirmation_proposals_plan_id", "confirmation_proposals", ["plan_id"])
    op.create_index("ix_confirmation_proposals_status", "confirmation_proposals", ["status"])


def downgrade() -> None:
    op.drop_index("ix_confirmation_proposals_status", table_name="confirmation_proposals")
    op.drop_index("ix_confirmation_proposals_plan_id", table_name="confirmation_proposals")
    op.drop_index("ix_confirmation_proposals_session_scope", table_name="confirmation_proposals")
    op.drop_table("confirmation_proposals")

    op.drop_index("ix_demo_sessions_token_fingerprint", table_name="demo_sessions")
    op.drop_table("demo_sessions")

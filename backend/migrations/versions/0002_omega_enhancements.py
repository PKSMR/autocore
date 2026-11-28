"""Omega Stage B schema enhancements.

Revision ID: 0002_omega_enhancements
Revises: 0001_initial
Create Date: 2026-11-28
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_omega_enhancements"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "installation_preferences",
        sa.Column("ui_language", sa.String(length=16), nullable=False, server_default=sa.text("'en'")),
    )
    op.add_column(
        "installation_preferences",
        sa.Column("input_language", sa.String(length=16), nullable=False, server_default=sa.text("'auto'")),
    )
    op.add_column(
        "installation_preferences",
        sa.Column("assisted_mode", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "installation_preferences",
        sa.Column("onboarding_completed", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "installation_preferences",
        sa.Column(
            "default_reminder_offset_minutes",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("60"),
        ),
    )
    op.add_column(
        "installation_preferences",
        sa.Column(
            "default_event_duration_minutes",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("60"),
        ),
    )
    op.add_column(
        "installation_preferences",
        sa.Column("briefing_on_startup", sa.Boolean(), nullable=False, server_default=sa.false()),
    )

    op.add_column(
        "calendar_events",
        sa.Column("status", sa.String(length=24), nullable=False, server_default=sa.text("'confirmed'")),
    )
    op.create_index("ix_calendar_events_status", "calendar_events", ["status"])

    op.create_table(
        "command_templates",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("normalized_name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("command_text", sa.Text(), nullable=False),
        sa.Column("preferred_language", sa.String(length=16), nullable=False),
        sa.Column("recurrence_rule", sa.String(length=24), nullable=False),
        sa.Column("recurrence_interval", sa.Integer(), nullable=False),
        sa.Column("recurrence_count", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("normalized_name", name="uq_command_templates_normalized_name"),
    )
    op.create_index("ix_command_templates_normalized_name", "command_templates", ["normalized_name"])

    op.create_table(
        "compensating_actions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("plan_id", sa.String(length=32), nullable=False),
        sa.Column("action_id", sa.String(length=32), nullable=False),
        sa.Column("target_type", sa.String(length=32), nullable=False),
        sa.Column("target_id", sa.String(length=32), nullable=False),
        sa.Column("previous_state_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["action_id"], ["actions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["plan_id"], ["plans.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_compensating_actions_plan_id", "compensating_actions", ["plan_id"])
    op.create_index("ix_compensating_actions_action_id", "compensating_actions", ["action_id"])
    op.create_index("ix_compensating_actions_target", "compensating_actions", ["target_type", "target_id"])


def downgrade() -> None:
    op.drop_index("ix_compensating_actions_target", table_name="compensating_actions")
    op.drop_index("ix_compensating_actions_action_id", table_name="compensating_actions")
    op.drop_index("ix_compensating_actions_plan_id", table_name="compensating_actions")
    op.drop_table("compensating_actions")

    op.drop_index("ix_command_templates_normalized_name", table_name="command_templates")
    op.drop_table("command_templates")

    op.drop_index("ix_calendar_events_status", table_name="calendar_events")
    with op.batch_alter_table("calendar_events") as batch_op:
        batch_op.drop_column("status")

    with op.batch_alter_table("installation_preferences") as batch_op:
        batch_op.drop_column("briefing_on_startup")
        batch_op.drop_column("default_event_duration_minutes")
        batch_op.drop_column("default_reminder_offset_minutes")
        batch_op.drop_column("onboarding_completed")
        batch_op.drop_column("assisted_mode")
        batch_op.drop_column("input_language")
        batch_op.drop_column("ui_language")

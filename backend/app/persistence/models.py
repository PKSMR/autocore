from __future__ import annotations

import secrets
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.persistence.database import Base


def utc_now() -> datetime:
    return datetime.now(UTC)


def new_id(prefix: str = "") -> str:
    uid = uuid4().hex[:16]
    return f"{prefix}_{uid}" if prefix else uid


class InstallationPreference(Base):
    __tablename__ = "installation_preferences"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default="default")
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    preferred_language: Mapped[str] = mapped_column(String(16), default="auto", nullable=False)
    tts_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    text_scale: Mapped[str] = mapped_column(String(16), default="normal", nullable=False)
    reduced_motion: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    demo_mode_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    ui_language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    input_language: Mapped[str] = mapped_column(String(16), default="auto", nullable=False)
    assisted_mode: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    onboarding_completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    default_reminder_offset_minutes: Mapped[int | None] = mapped_column(Integer, default=None, nullable=True)
    default_event_duration_minutes: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    briefing_on_startup: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class Contact(Base):
    __tablename__ = "contacts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("cnt"))
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    phone_e164: Mapped[str | None] = mapped_column(String(32), nullable=True)
    email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    relationship_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    aliases_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class ConversationSession(Base):
    __tablename__ = "conversation_sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("ses"))
    title: Mapped[str] = mapped_column(String(200), default="Voice Session", nullable=False)
    active_plan_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class Plan(Base):
    __tablename__ = "plans"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("pln"))
    session_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("conversation_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    current_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False, index=True)
    source_transcript: Mapped[str] = mapped_column(Text, nullable=False)
    interpretation_mode: Mapped[str] = mapped_column(String(32), default="deterministic", nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    actions: Mapped[list[ActionRecord]] = relationship(
        back_populates="plan", cascade="all, delete-orphan", order_by="ActionRecord.execution_order"
    )
    revisions: Mapped[list[PlanRevision]] = relationship(
        back_populates="plan", cascade="all, delete-orphan", order_by="PlanRevision.version"
    )
    clarifications: Mapped[list[ClarificationRecord]] = relationship(
        back_populates="plan", cascade="all, delete-orphan"
    )


class PlanRevision(Base):
    __tablename__ = "plan_revisions"
    __table_args__ = (UniqueConstraint("plan_id", "version", name="uq_plan_revision_version"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("rev"))
    plan_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("plans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    source_text: Mapped[str] = mapped_column(Text, nullable=False)
    interpretation_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    change_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    plan: Mapped[Plan] = relationship(back_populates="revisions")


class ActionRecord(Base):
    __tablename__ = "actions"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_action_idempotency_key"),
        Index("ix_actions_plan_status", "plan_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("act"))
    plan_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("plans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plan_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
    execution_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    params_json: Mapped[str] = mapped_column(Text, nullable=False)
    params_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    depends_on_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    data_dependencies_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)

    required_capability: Mapped[str] = mapped_column(String(64), nullable=False)
    required_permission: Mapped[str] = mapped_column(String(64), nullable=False)
    requires_confirmation: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), default="medium", nullable=False)

    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(96), nullable=False)
    execution_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    execution_claimed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    external_ref: Mapped[str | None] = mapped_column(String(256), nullable=True)
    human_title: Mapped[str] = mapped_column(String(200), nullable=False)
    human_description: Mapped[str] = mapped_column(Text, nullable=False)
    result_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    plan: Mapped[Plan] = relationship(back_populates="actions")


class ApprovalRecord(Base):
    __tablename__ = "approvals"
    __table_args__ = (
        Index("ix_approvals_action_valid", "action_id", "is_valid"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("apr"))
    plan_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("plans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    action_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("actions.id", ondelete="CASCADE"), nullable=False
    )
    plan_version: Mapped[int] = mapped_column(Integer, nullable=False)
    params_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    decision: Mapped[str] = mapped_column(String(24), nullable=False)  # approved | rejected
    approved_via: Mapped[str] = mapped_column(String(32), default="ui", nullable=False)
    is_valid: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    invalidated_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ClarificationRecord(Base):
    __tablename__ = "clarifications"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("clr"))
    plan_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("plans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plan_version: Mapped[int] = mapped_column(Integer, nullable=False)
    action_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("actions.id", ondelete="CASCADE"), nullable=True
    )
    field_name: Mapped[str] = mapped_column(String(64), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    options_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    allowed_format: Mapped[str] = mapped_column(String(32), default="choice_or_text", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    resolved_value_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    plan: Mapped[Plan] = relationship(back_populates="clarifications")


class ExecutionAttempt(Base):
    __tablename__ = "execution_attempts"
    __table_args__ = (
        UniqueConstraint("action_id", "attempt_number", name="uq_exec_attempt_num"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("exe"))
    action_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("actions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plan_version: Mapped[int] = mapped_column(Integer, nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(96), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    error_classification: Mapped[str | None] = mapped_column(String(32), nullable=True)
    external_ref: Mapped[str | None] = mapped_column(String(256), nullable=True)
    outcome_payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CalendarEvent(Base):
    __tablename__ = "calendar_events"
    __table_args__ = (
        UniqueConstraint("ics_uid", name="uq_calendar_ics_uid"),
        Index("ix_calendar_events_start", "start_at_utc"),
        Index("ix_calendar_events_status", "status"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("evt"))
    action_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("actions.id", ondelete="SET NULL"), nullable=True, unique=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    start_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    ics_uid: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="confirmed", nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    __mapper_args__ = {"version_id_col": revision}


class TaskItem(Base):
    __tablename__ = "tasks"
    __table_args__ = (Index("ix_tasks_status", "status"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("tsk"))
    action_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("actions.id", ondelete="SET NULL"), nullable=True, unique=True
    )
    plan_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("plans.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    due_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    __mapper_args__ = {"version_id_col": revision}


class ReminderItem(Base):
    __tablename__ = "reminders"
    __table_args__ = (Index("ix_reminders_remind_at", "remind_at_utc", "status"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("rem"))
    action_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("actions.id", ondelete="SET NULL"), nullable=True, unique=True
    )
    plan_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("plans.id", ondelete="SET NULL"), nullable=True
    )
    linked_event_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("calendar_events.id", ondelete="SET NULL"), nullable=True
    )
    linked_task_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    remind_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    offset_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="scheduled", nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    __mapper_args__ = {"version_id_col": revision}


class CommunicationDraft(Base):
    __tablename__ = "communication_drafts"
    __table_args__ = (Index("ix_drafts_channel_status", "channel", "status"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("drf"))
    action_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("actions.id", ondelete="SET NULL"), nullable=True, unique=True
    )
    channel: Mapped[str] = mapped_column(String(24), nullable=False)  # whatsapp | email
    contact_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True
    )
    recipient_name: Mapped[str] = mapped_column(String(120), nullable=False)
    recipient_address: Mapped[str] = mapped_column(String(254), nullable=False)
    subject: Mapped[str | None] = mapped_column(String(300), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    action_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="awaiting_user_action", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class CommandTemplate(Base):
    __tablename__ = "command_templates"
    __table_args__ = (
        UniqueConstraint("normalized_name", name="uq_command_templates_normalized_name"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("tpl"))
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    command_text: Mapped[str] = mapped_column(Text, nullable=False)
    preferred_language: Mapped[str] = mapped_column(String(16), default="auto", nullable=False)
    recurrence_rule: Mapped[str] = mapped_column(String(24), default="none", nullable=False)
    recurrence_interval: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    recurrence_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class CompensatingActionRecord(Base):
    __tablename__ = "compensating_actions"
    __table_args__ = (
        Index("ix_compensating_actions_action_id", "action_id"),
        Index("ix_compensating_actions_target", "target_type", "target_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("und"))
    plan_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("plans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    action_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("actions.id", ondelete="CASCADE"), nullable=False
    )
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[str] = mapped_column(String(32), nullable=False)
    previous_state_json: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)  # completed | rejected
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class DemoSessionRecord(Base):
    """Durable server-side demo session record bound to an HMAC fingerprint of demo_access_token."""

    __tablename__ = "demo_sessions"

    sid: Mapped[str] = mapped_column(String(64), primary_key=True)
    token_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    expires_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ConfirmationProposalRecord(Base):
    """Server-issued, single-use, session-scoped confirmation proposal for sensitive mutations."""

    __tablename__ = "confirmation_proposals"

    id: Mapped[str] = mapped_column(
        String(64), primary_key=True, default=lambda: secrets.token_urlsafe(24)
    )
    session_scope: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    operation_type: Mapped[str] = mapped_column(String(32), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    plan_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("plans.id", ondelete="CASCADE"), nullable=True, index=True
    )
    plan_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_action_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    action_params_hashes_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    target_record_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expected_record_revision: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_binding_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancel_linked_reminders: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    summary_en: Mapped[str] = mapped_column(Text, default="", nullable=False)
    summary_hi: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False, index=True)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    expires_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ImportPreviewRecord(Base):
    """Server-side single-use preview state binding bundle hash, replace option, and DB revision fingerprint."""

    __tablename__ = "import_previews"

    id: Mapped[str] = mapped_column(
        String(64), primary_key=True, default=lambda: f"imp_{secrets.token_urlsafe(20)}"
    )
    session_scope: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    preview_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    replace_existing: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    db_state_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False, index=True)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    expires_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

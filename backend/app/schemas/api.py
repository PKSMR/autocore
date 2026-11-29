from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

_EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")


def validate_email_field(value: str) -> str:
    cleaned = value.strip()
    if any(ch in cleaned for ch in ("\r", "\n", "\x00")) or len(cleaned) > 254:
        raise ValueError("Invalid email address.")
    try:
        from email_validator import validate_email as _ev_validate
        return _ev_validate(cleaned, check_deliverability=False).normalized
    except ImportError:
        if not _EMAIL_RE.match(cleaned):
            raise ValueError("Invalid email address format.") from None
        return cleaned.lower()


def normalize_utc_datetime(value: datetime) -> datetime:
    """Normalize naive SQLite datetimes as UTC and convert aware datetimes to UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


ValidatedEmail = Annotated[str, AfterValidator(validate_email_field)]
UTCDatetime = Annotated[datetime, AfterValidator(normalize_utc_datetime)]


class StrictAPIModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# --- Demo Auth ---


class AuthSessionCreateRequest(StrictAPIModel):
    token: str = Field(min_length=1, max_length=512)


class AuthSessionResponse(BaseModel):
    auth_required: bool
    authenticated: bool
    mode: Literal["open", "demo_protected"]


# --- Health & Capabilities ---


class ModelStatusResponse(BaseModel):
    name: str
    state: Literal["not_installed", "downloading", "initializing", "ready", "failed", "disabled"]
    provider: str
    detail: str


class CapabilitiesResponse(BaseModel):
    app_name: str
    version: str
    mode: Literal["standalone", "connected"]
    default_timezone: str
    stt: ModelStatusResponse
    llm: ModelStatusResponse
    deterministic_fallback_available: bool = True
    wispr_flow_input_supported: bool = True
    supported_action_types: list[str]
    connectors: dict[str, dict[str, Any]]


# --- Contacts ---


class ContactCreateRequest(StrictAPIModel):
    name: str = Field(min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=32)
    email: ValidatedEmail | None = None
    relationship_label: str | None = Field(default=None, max_length=64)
    aliases: list[str] = Field(default_factory=list, max_length=10)
    pronunciation_hint: str | None = Field(default=None, max_length=120)
    allow_duplicate_aliases: bool = False
    is_demo: bool = False


class ContactUpdateRequest(StrictAPIModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=32)
    email: ValidatedEmail | None = None
    relationship_label: str | None = Field(default=None, max_length=64)
    aliases: list[str] | None = Field(default=None, max_length=10)
    pronunciation_hint: str | None = Field(default=None, max_length=120)
    allow_duplicate_aliases: bool = False


class ContactResponse(BaseModel):
    id: str
    name: str
    phone_e164: str | None
    email: str | None
    relationship_label: str | None
    aliases: list[str]
    pronunciation_hint: str | None = None
    is_demo: bool
    created_at: UTCDatetime
    updated_at: UTCDatetime


# --- Speech ---


class TranscriptionResponse(BaseModel):
    status: Literal[
        "transcription_successful",
        "no_speech_detected",
        "model_loading",
        "model_unavailable",
        "transcription_failed",
    ]
    text: str
    language: str | None = None
    duration_seconds: float | None = None
    requires_review: bool = True
    message: str


# --- Plans, Clarifications, Approvals, Execution ---


class InterpretRequest(StrictAPIModel):
    text: str = Field(min_length=1, max_length=1000)
    session_id: str | None = Field(default=None, max_length=32)
    timezone: str | None = Field(default=None, max_length=64)
    input_source: Literal["voice_stt", "wispr_flow", "manual_text"] = "manual_text"
    force_new_plan: bool = False


class ClarificationOption(BaseModel):
    value: str
    label: str
    description: str | None = None


class ClarificationResponseItem(BaseModel):
    id: str
    plan_id: str
    plan_version: int
    action_id: str | None
    field_name: str
    question: str
    options: list[ClarificationOption]
    allowed_format: str
    status: str


class ActionResponseItem(BaseModel):
    id: str
    plan_id: str
    plan_version: int
    action_type: str
    execution_order: int
    params: dict[str, Any]
    params_hash: str
    depends_on: list[str]
    data_dependencies: list[str]
    required_capability: str
    required_permission: str
    requires_confirmation: bool
    risk_level: str
    status: str
    status_label: str
    idempotency_key: str
    execution_attempts: int
    external_ref: str | None
    human_title: str
    human_description: str
    result_summary: str | None
    result_payload: dict[str, Any] | None
    error_code: str | None
    error_message: str | None
    conflicts: list[dict[str, Any]] = Field(default_factory=list)
    conflict_warning: str | None = None
    explanation: dict[str, Any] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: UTCDatetime
    updated_at: UTCDatetime


class PlanResponse(BaseModel):
    id: str
    session_id: str
    current_version: int
    status: str
    status_label: str
    source_transcript: str
    interpretation_mode: str
    summary: str
    timezone: str
    actions: list[ActionResponseItem]
    pending_clarifications: list[ClarificationResponseItem]
    spoken_summary: str
    conflicts: list[dict[str, Any]] = Field(default_factory=list)
    explanation: dict[str, Any] | None = None
    created_at: UTCDatetime
    updated_at: UTCDatetime


class InterpretResponse(BaseModel):
    outcome: Literal[
        "plan_created",
        "plan_updated",
        "clarification_needed",
        "approval_recorded",
        "plan_cancelled",
        "unsupported",
    ]
    message: str
    spoken_feedback: str
    plan: PlanResponse | None = None


class ClarificationResolveRequest(StrictAPIModel):
    plan_version: int = Field(ge=1)
    selected_option_value: str | None = Field(default=None, max_length=200)
    free_text_value: str | None = Field(default=None, max_length=300)
    cancel_clarification: bool = False


class ActionPatchRequest(StrictAPIModel):
    plan_version: int = Field(ge=1)
    params: dict[str, Any]


class PlanApprovalRequest(StrictAPIModel):
    plan_version: int = Field(ge=1)
    action_ids: list[str] | None = None  # None => approve all eligible pending actions
    decision: Literal["approved", "rejected"] = "approved"
    approved_via: Literal["ui", "voice_in_context"] = "ui"


class PlanExecuteRequest(StrictAPIModel):
    plan_version: int = Field(ge=1)
    action_ids: list[str] | None = None


class ActionRetryRequest(StrictAPIModel):
    plan_version: int = Field(ge=1)


# --- Local Domain Resources ---


class CalendarEventResponse(BaseModel):
    id: str
    action_id: str | None
    title: str
    start_at_utc: UTCDatetime
    end_at_utc: UTCDatetime
    timezone: str
    location: str | None
    description: str | None
    ics_uid: str
    status: str = "confirmed"
    created_at: UTCDatetime


class TaskResponse(BaseModel):
    id: str
    action_id: str | None
    plan_id: str | None
    title: str
    description: str | None
    due_at_utc: UTCDatetime | None
    timezone: str
    status: str
    completed_at: UTCDatetime | None
    created_at: UTCDatetime


class TaskUpdateRequest(StrictAPIModel):
    status: Literal["pending", "completed"] | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)


class ReminderResponse(BaseModel):
    id: str
    action_id: str | None
    plan_id: str | None
    linked_event_id: str | None
    linked_task_id: str | None
    title: str
    remind_at_utc: UTCDatetime
    timezone: str
    offset_minutes: int | None
    status: str
    delivered_at: UTCDatetime | None
    created_at: UTCDatetime


class CommunicationDraftResponse(BaseModel):
    id: str
    action_id: str | None
    channel: str
    contact_id: str | None
    recipient_name: str
    recipient_address: str
    subject: str | None
    body: str
    action_url: str | None
    status: str
    created_at: UTCDatetime


class PreferencesResponse(BaseModel):
    timezone: str
    preferred_language: str
    tts_enabled: bool
    text_scale: str
    reduced_motion: bool
    demo_mode_enabled: bool
    ui_language: str = "en"
    input_language: str = "auto"
    assisted_mode: bool = False
    onboarding_completed: bool = False
    default_reminder_offset_minutes: int | None = None
    default_event_duration_minutes: int = 60
    briefing_on_startup: bool = False


class PreferencesUpdateRequest(StrictAPIModel):
    timezone: str | None = Field(default=None, max_length=64)
    preferred_language: Literal["auto", "en", "hi", "hinglish"] | None = None
    tts_enabled: bool | None = None
    text_scale: Literal["normal", "large", "xl"] | None = None
    reduced_motion: bool | None = None
    demo_mode_enabled: bool | None = None
    ui_language: Literal["en", "hi", "hinglish"] | None = None
    input_language: Literal["auto", "en", "hi", "hinglish"] | None = None
    assisted_mode: bool | None = None
    onboarding_completed: bool | None = None
    default_reminder_offset_minutes: int | None = Field(default=None, ge=0, le=10080)
    default_event_duration_minutes: int | None = Field(default=None, ge=5, le=1440)
    briefing_on_startup: bool | None = None


# --- Stage B Assistant Routing, Briefing, Templates, Undo, Portability, Conflicts ---


class AssistantRouteRequest(StrictAPIModel):
    text: str = Field(min_length=1, max_length=1000)
    session_id: str | None = Field(default=None, max_length=32)
    timezone: str | None = Field(default=None, max_length=64)
    input_source: Literal["voice_stt", "wispr_flow", "manual_text"] = "manual_text"
    force_new_plan: bool = False
    active_plan_id: str | None = Field(default=None, max_length=32)
    active_plan_version: int | None = Field(default=None, ge=1)
    explicit_confirmation_context: bool = False


class ConfirmationProposalResponse(BaseModel):
    id: str
    operation_type: Literal[
        "approve_all",
        "approve_action",
        "reject_action",
        "cancel_plan",
        "execute_plan",
        "undo",
    ]
    decision: str
    plan_id: str | None = None
    plan_version: int | None = None
    target_action_ids: list[str] = Field(default_factory=list)
    target_record_id: str | None = None
    cancel_linked_reminders: bool = False
    summary_en: str = ""
    summary_hi: str = ""
    status: str
    created_at_utc: UTCDatetime
    expires_at_utc: UTCDatetime
    consumed_at_utc: UTCDatetime | None = None


class ConfirmationConfirmRequest(StrictAPIModel):
    action_ids: list[str] | None = None
    cancel_linked_reminders: bool | None = None


class ConfirmationActionResponse(BaseModel):
    proposal: ConfirmationProposalResponse
    plan: PlanResponse | None = None
    undo_result: "UndoExecuteResponse | None" = None
    message: str


class AssistantRouteResponse(BaseModel):
    route_type: Literal[
        "navigate",
        "voice_auth",
        "retrieve",
        "briefing",
        "undo",
        "record_edit",
        "plan_or_correction",
    ]
    language_detected: str = "en"
    is_read_only: bool = False
    requires_confirmation: bool = False
    message: str
    spoken_feedback: str
    rejection_reason: str | None = None
    navigate: dict[str, Any] | None = None
    voice_auth: dict[str, Any] | None = None
    retrieval: dict[str, Any] | None = None
    briefing: dict[str, Any] | None = None
    undo: dict[str, Any] | None = None
    undo_candidates: list[dict[str, Any]] = Field(default_factory=list)
    record_edit: dict[str, Any] | None = None
    interpret: InterpretResponse | None = None
    plan: PlanResponse | None = None
    confirmation_proposal: ConfirmationProposalResponse | None = None


class DailyBriefingResponse(BaseModel):
    date_local: str
    timezone: str
    language: str
    appointments_today: list[dict[str, Any]]
    next_upcoming_event: dict[str, Any] | None = None
    due_tasks: list[dict[str, Any]]
    overdue_tasks: list[dict[str, Any]]
    reminders: list[dict[str, Any]]
    overdue_reminders: list[dict[str, Any]]
    counts: dict[str, int]
    summary_en: str
    summary_hi: str
    summary: str


class TemplateCreateRequest(StrictAPIModel):
    name: str = Field(min_length=1, max_length=120)
    command_text: str = Field(min_length=1, max_length=1000)
    description: str | None = Field(default=None, max_length=1000)
    preferred_language: Literal["auto", "en", "hi", "hinglish"] = "auto"
    recurrence_rule: Literal["none", "daily", "weekly"] = "none"
    recurrence_interval: int = Field(default=1, ge=1, le=365)
    recurrence_count: int | None = Field(default=None, ge=1, le=365)


class TemplateUpdateRequest(StrictAPIModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    command_text: str | None = Field(default=None, min_length=1, max_length=1000)
    description: str | None = Field(default=None, max_length=1000)
    preferred_language: Literal["auto", "en", "hi", "hinglish"] | None = None
    recurrence_rule: Literal["none", "daily", "weekly"] | None = None
    recurrence_interval: int | None = Field(default=None, ge=1, le=365)
    recurrence_count: int | None = Field(default=None, ge=1, le=365)


class TemplateInvokeRequest(StrictAPIModel):
    session_id: str | None = Field(default=None, max_length=32)
    timezone: str | None = Field(default=None, max_length=64)


class TemplateResponse(BaseModel):
    id: str
    name: str
    description: str | None
    command_text: str
    preferred_language: str
    recurrence_rule: str
    recurrence_interval: int
    recurrence_count: int | None
    created_at: UTCDatetime
    updated_at: UTCDatetime


class TemplateInvokeResponse(InterpretResponse):
    template_id: str


class UndoEligibleTargetResponse(BaseModel):
    action_id: str
    plan_id: str
    action_type: str
    human_title: str
    target_type: str
    target_id: str
    target_title: str | None = None
    target_description: str | None = None
    target_status: str | None = None
    target_scheduled_at_utc: str | None = None
    target_timezone: str | None = None
    target_created_at: str | None = None
    target_revision: int | None = None
    target_updated_at: str | None = None
    compensation_operation: str | None = None
    linked_summary: str | None = None
    completed_at: str


class UndoProposeRequest(StrictAPIModel):
    action_id: str = Field(min_length=1, max_length=32)
    expected_target_revision: int | None = Field(default=None, ge=1)
    expected_target_updated_at: datetime | None = None
    cancel_linked_reminders: bool = False


class UndoExecuteRequest(StrictAPIModel):
    action_id: str = Field(min_length=1, max_length=32)
    expected_target_revision: int | None = Field(default=None, ge=1)
    expected_target_updated_at: datetime | None = None
    cancel_linked_reminders: bool = False


class UndoExecuteResponse(BaseModel):
    status: Literal["completed", "already_reverted", "rejected"]
    reversible: bool
    already_reverted: bool
    compensating_action_id: str
    action_id: str
    plan_id: str
    target_type: str
    target_id: str
    summary: str | None = None
    reason_code: str | None = None
    explanation: str | None = None


class ImportPreviewResponse(BaseModel):
    schema_version: str
    valid: bool
    preview_id: str | None = None
    preview_hash: str | None = None
    replace_existing: bool | None = None
    expires_at_utc: UTCDatetime | None = None
    counts: dict[str, Any]
    duplicates: dict[str, Any]


class ImportApplyResponse(BaseModel):
    schema_version: str
    preview_id: str | None = None
    preview_hash: str | None = None
    replace_existing: bool
    created: dict[str, int]
    updated: dict[str, int]
    skipped: dict[str, int]


class CalendarConflictCheckRequest(StrictAPIModel):
    start_at_utc: datetime
    end_at_utc: datetime | None = None
    duration_minutes: int | None = Field(default=None, ge=5, le=1440)
    exclude_event_id: str | None = Field(default=None, max_length=32)
    timezone: str = Field(default="Asia/Kolkata", max_length=64)


class CalendarConflictItem(BaseModel):
    event_id: str
    title: str
    start_at_utc: UTCDatetime
    end_at_utc: UTCDatetime
    timezone: str
    status: str


class CalendarConflictCheckResponse(BaseModel):
    has_conflict: bool
    conflict_warning: str | None = None
    conflicts: list[CalendarConflictItem]

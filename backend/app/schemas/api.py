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
    is_demo: bool = False


class ContactUpdateRequest(StrictAPIModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=32)
    email: ValidatedEmail | None = None
    relationship_label: str | None = Field(default=None, max_length=64)
    aliases: list[str] | None = Field(default=None, max_length=10)


class ContactResponse(BaseModel):
    id: str
    name: str
    phone_e164: str | None
    email: str | None
    relationship_label: str | None
    aliases: list[str]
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


class PreferencesUpdateRequest(StrictAPIModel):
    timezone: str | None = Field(default=None, max_length=64)
    preferred_language: Literal["auto", "en", "hi", "hinglish"] | None = None
    tts_enabled: bool | None = None
    text_scale: Literal["normal", "large", "xl"] | None = None
    reduced_motion: bool | None = None
    demo_mode_enabled: bool | None = None

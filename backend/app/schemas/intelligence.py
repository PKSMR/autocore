from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ProposedActionSpec(StrictSchema):
    ref_id: str = Field(min_length=1, max_length=32)
    action_type: Literal[
        "calendar_create_event",
        "calendar_export_ics",
        "calendar_reschedule",
        "task_create",
        "task_complete",
        "task_reopen",
        "task_rename",
        "reminder_create",
        "reminder_reschedule",
        "reminder_cancel",
        "whatsapp_prepare",
        "email_draft",
    ]
    params: dict[str, Any]
    depends_on_refs: list[str] = Field(default_factory=list)
    data_dependency_refs: list[str] = Field(default_factory=list)
    human_title: str = Field(min_length=1, max_length=200)
    human_description: str = Field(min_length=1, max_length=500)


class ProposedCorrection(StrictSchema):
    operation: Literal[
        "update_time",
        "update_date",
        "update_offset",
        "replace_recipient",
        "remove_action",
        "add_action",
        "revert_last",
        "cancel_plan",
    ]
    target_hint: str = Field(default="auto", max_length=64)
    new_hour: int | None = Field(default=None, ge=0, le=23)
    new_minute: int | None = Field(default=None, ge=0, le=59)
    new_meridiem: Literal["am", "pm"] | None = None
    new_date_expr: str | None = Field(default=None, max_length=64)
    new_offset_minutes: int | None = Field(default=None, ge=0, le=10080)
    new_recipient_query: str | None = Field(default=None, max_length=120)
    exclude_recipient_query: str | None = Field(default=None, max_length=120)
    new_action: ProposedActionSpec | None = None


class IntelligenceOutput(StrictSchema):
    kind: Literal[
        "new_plan",
        "correction",
        "approval",
        "rejection",
        "unsupported",
    ]
    interpretation_mode: Literal["local_llm", "deterministic_fallback"]
    language_detected: Literal["en", "hi", "hinglish", "unknown"] = "hinglish"
    summary: str = Field(min_length=1, max_length=500)
    actions: list[ProposedActionSpec] = Field(default_factory=list, max_length=10)
    corrections: list[ProposedCorrection] = Field(default_factory=list, max_length=10)
    unsupported_reason: str | None = Field(default=None, max_length=500)
    excluded_recipients: list[str] = Field(default_factory=list, max_length=10)


RouteType = Literal[
    "navigate",
    "voice_auth",
    "retrieve",
    "briefing",
    "undo",
    "record_edit",
    "plan_or_correction",
]
NavigationTarget = Literal[
    "home",
    "history",
    "contacts",
    "calendar",
    "tasks",
    "reminders",
    "settings",
]
VoiceAuthDecision = Literal[
    "approve_all",
    "approve_action",
    "reject_action",
    "cancel_plan",
    "execute_plan",
    "defer_execute",
    "read_again",
    "rejected",
]
RetrieveDomain = Literal["calendar", "tasks", "reminders", "drafts", "history"]
DateScope = Literal["today", "tomorrow", "this_week", "overdue", "recent", "upcoming", "all"]
UndoTargetType = Literal["task", "task_completion", "reminder", "calendar_event", "last_action"]
RecordEditType = Literal[
    "task_reopen",
    "task_rename",
    "calendar_reschedule",
    "reminder_reschedule",
    "reminder_cancel",
]


class NavigatePayload(StrictSchema):
    target: NavigationTarget
    matched_phrase: str | None = Field(default=None, max_length=120)


class VoiceAuthCandidate(StrictSchema):
    action_id: str = Field(min_length=1, max_length=64)
    action_type: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)


class VoiceAuthPayload(StrictSchema):
    decision: VoiceAuthDecision
    plan_id: str | None = Field(default=None, max_length=64)
    target_action_type: str | None = Field(default=None, max_length=64)
    target_action_ids: list[str] = Field(default_factory=list)
    needs_disambiguation: bool = False
    clarification_question: str | None = Field(default=None, max_length=500)
    candidates: list[VoiceAuthCandidate] = Field(default_factory=list)
    rejected_reason: str | None = Field(default=None, max_length=500)
    rejection_category: str | None = Field(default=None, max_length=64)
    approve_execute_separated: bool = True


class RetrievePayload(StrictSchema):
    query_domain: RetrieveDomain
    date_scope: DateScope = "all"
    status_filter: str | None = Field(default=None, max_length=64)
    entity_query: str | None = Field(default=None, max_length=200)
    channel_filter: Literal["whatsapp", "email"] | None = None


class BriefingPayload(StrictSchema):
    date_scope: Literal["today"] = "today"
    language: Literal["en", "hi", "hinglish", "unknown"] = "en"


class UndoPayload(StrictSchema):
    target_type: UndoTargetType
    entity_query: str | None = Field(default=None, max_length=200)


class RecordEditPayload(StrictSchema):
    edit_type: RecordEditType
    target_query: str | None = Field(default=None, max_length=200)
    new_title: str | None = Field(default=None, max_length=200)
    new_datetime_expr: str | None = Field(default=None, max_length=120)
    resolved_start_at_utc: str | None = Field(default=None, max_length=64)
    timezone: str = Field(default="Asia/Kolkata", max_length=64)
    date_missing: bool = False
    time_ambiguous: bool = False


class RouterResult(StrictSchema):
    route_type: RouteType
    language_detected: Literal["en", "hi", "hinglish", "unknown"] = "en"
    is_read_only: bool = False
    requires_confirmation: bool = False
    navigate: NavigatePayload | None = None
    voice_auth: VoiceAuthPayload | None = None
    retrieve: RetrievePayload | None = None
    briefing: BriefingPayload | None = None
    undo: UndoPayload | None = None
    record_edit: RecordEditPayload | None = None
    rejection_reason: str | None = Field(default=None, max_length=500)
    spoken_feedback: str | None = Field(default=None, max_length=500)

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
        "task_create",
        "task_complete",
        "reminder_create",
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

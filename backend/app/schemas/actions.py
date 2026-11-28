from __future__ import annotations

import hashlib
import json
from datetime import datetime
from enum import Enum
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ActionType(str, Enum):
    CALENDAR_CREATE_EVENT = "calendar_create_event"
    CALENDAR_EXPORT_ICS = "calendar_export_ics"
    CALENDAR_RESCHEDULE = "calendar_reschedule"
    TASK_CREATE = "task_create"
    TASK_COMPLETE = "task_complete"
    TASK_REOPEN = "task_reopen"
    TASK_RENAME = "task_rename"
    REMINDER_CREATE = "reminder_create"
    REMINDER_RESCHEDULE = "reminder_reschedule"
    REMINDER_CANCEL = "reminder_cancel"
    WHATSAPP_PREPARE = "whatsapp_prepare"
    EMAIL_DRAFT = "email_draft"


class ActionStatus(str, Enum):
    DRAFT = "draft"
    NEEDS_CLARIFICATION = "needs_clarification"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    READY = "ready"
    EXECUTING = "executing"
    COMPLETED = "completed"
    AWAITING_USER_ACTION = "awaiting_user_action"
    FAILED = "failed"
    UNKNOWN_OUTCOME = "unknown_outcome"
    CANCELLED = "cancelled"
    BLOCKED = "blocked"


class PlanStatus(str, Enum):
    DRAFT = "draft"
    NEEDS_CLARIFICATION = "needs_clarification"
    AWAITING_APPROVAL = "awaiting_approval"
    READY = "ready"
    EXECUTING = "executing"
    COMPLETED = "completed"
    PARTIALLY_COMPLETED = "partially_completed"
    AWAITING_USER_ACTION = "awaiting_user_action"
    FAILED = "failed"
    CANCELLED = "cancelled"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ErrorClassification(str, Enum):
    VALIDATION = "validation"
    AUTHORIZATION = "authorization"
    TRANSIENT = "transient"
    PERMANENT = "permanent"
    UNKNOWN_OUTCOME = "unknown_outcome"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CalendarCreateParams(StrictModel):
    action_type: Literal["calendar_create_event"] = "calendar_create_event"
    title: str = Field(min_length=1, max_length=200)
    start_at_utc: datetime | None = None
    end_at_utc: datetime | None = None
    duration_minutes: int = Field(default=60, ge=5, le=1440)
    timezone: str = Field(default="Asia/Kolkata", min_length=1, max_length=64)
    location: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    date_missing: bool = False
    time_ambiguous: bool = False
    ambiguity_note: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def check_interval(self) -> CalendarCreateParams:
        if self.start_at_utc and self.end_at_utc and self.end_at_utc <= self.start_at_utc:
            raise ValueError("end_at_utc must be strictly after start_at_utc")
        return self


class CalendarExportParams(StrictModel):
    action_type: Literal["calendar_export_ics"] = "calendar_export_ics"
    event_id: str | None = Field(default=None, max_length=32)
    source_action_ref: str | None = Field(default=None, max_length=64)
    title: str | None = Field(default=None, max_length=200)


class TaskCreateParams(StrictModel):
    action_type: Literal["task_create"] = "task_create"
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    due_at_utc: datetime | None = None
    timezone: str = Field(default="Asia/Kolkata", min_length=1, max_length=64)


class TaskCompleteParams(StrictModel):
    action_type: Literal["task_complete"] = "task_complete"
    task_id: str | None = Field(default=None, max_length=32)
    task_title_query: str | None = Field(default=None, max_length=200)


class ReminderCreateParams(StrictModel):
    action_type: Literal["reminder_create"] = "reminder_create"
    title: str = Field(min_length=1, max_length=200)
    remind_at_utc: datetime | None = None
    offset_minutes: int | None = Field(default=None, ge=0, le=10080)
    source_action_ref: str | None = Field(default=None, max_length=64)
    linked_event_id: str | None = Field(default=None, max_length=32)
    linked_task_id: str | None = Field(default=None, max_length=32)
    timezone: str = Field(default="Asia/Kolkata", min_length=1, max_length=64)
    time_ambiguous: bool = False


class WhatsAppPrepareParams(StrictModel):
    action_type: Literal["whatsapp_prepare"] = "whatsapp_prepare"
    recipient_query: str = Field(min_length=1, max_length=120)
    contact_id: str | None = Field(default=None, max_length=32)
    recipient_name: str | None = Field(default=None, max_length=120)
    phone_e164: str | None = Field(default=None, max_length=32)
    message: str = Field(min_length=1, max_length=2000)
    source_action_ref: str | None = Field(default=None, max_length=64)
    message_template: str | None = Field(default=None, max_length=2000)


class EmailDraftParams(StrictModel):
    action_type: Literal["email_draft"] = "email_draft"
    recipient_query: str = Field(min_length=1, max_length=120)
    contact_id: str | None = Field(default=None, max_length=32)
    recipient_name: str | None = Field(default=None, max_length=120)
    recipient_email: str | None = Field(default=None, max_length=254)
    subject: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=4000)
    source_action_ref: str | None = Field(default=None, max_length=64)
    body_template: str | None = Field(default=None, max_length=4000)


class TaskReopenParams(StrictModel):
    action_type: Literal["task_reopen"] = "task_reopen"
    task_id: str | None = Field(default=None, max_length=32)
    task_title_query: str | None = Field(default=None, max_length=200)


class TaskRenameParams(StrictModel):
    action_type: Literal["task_rename"] = "task_rename"
    task_id: str | None = Field(default=None, max_length=32)
    task_title_query: str | None = Field(default=None, max_length=200)
    new_title: str = Field(min_length=1, max_length=200)


class CalendarRescheduleParams(StrictModel):
    action_type: Literal["calendar_reschedule"] = "calendar_reschedule"
    event_id: str | None = Field(default=None, max_length=32)
    event_title_query: str | None = Field(default=None, max_length=200)
    new_start_at_utc: datetime | None = None
    new_end_at_utc: datetime | None = None
    duration_minutes: int | None = Field(default=None, ge=5, le=1440)
    timezone: str = Field(default="Asia/Kolkata", min_length=1, max_length=64)

    @model_validator(mode="after")
    def check_interval(self) -> CalendarRescheduleParams:
        if (
            self.new_start_at_utc
            and self.new_end_at_utc
            and self.new_end_at_utc <= self.new_start_at_utc
        ):
            raise ValueError("new_end_at_utc must be strictly after new_start_at_utc")
        return self


class ReminderRescheduleParams(StrictModel):
    action_type: Literal["reminder_reschedule"] = "reminder_reschedule"
    reminder_id: str | None = Field(default=None, max_length=32)
    reminder_title_query: str | None = Field(default=None, max_length=200)
    new_remind_at_utc: datetime | None = None
    offset_minutes: int | None = Field(default=None, ge=0, le=10080)
    timezone: str = Field(default="Asia/Kolkata", min_length=1, max_length=64)


class ReminderCancelParams(StrictModel):
    action_type: Literal["reminder_cancel"] = "reminder_cancel"
    reminder_id: str | None = Field(default=None, max_length=32)
    reminder_title_query: str | None = Field(default=None, max_length=200)


ActionParamsUnion = Annotated[
    Union[
        CalendarCreateParams,
        CalendarExportParams,
        CalendarRescheduleParams,
        TaskCreateParams,
        TaskCompleteParams,
        TaskReopenParams,
        TaskRenameParams,
        ReminderCreateParams,
        ReminderRescheduleParams,
        ReminderCancelParams,
        WhatsAppPrepareParams,
        EmailDraftParams,
    ],
    Field(discriminator="action_type"),
]


def validate_action_params(action_type: ActionType | str, raw_params: dict) -> ActionParamsUnion:
    """Parse and validate typed action parameters strictly against the discriminated union."""
    type_value = action_type.value if isinstance(action_type, ActionType) else action_type
    payload = {**raw_params, "action_type": type_value}
    model_map: dict[str, type[StrictModel]] = {
        ActionType.CALENDAR_CREATE_EVENT.value: CalendarCreateParams,
        ActionType.CALENDAR_EXPORT_ICS.value: CalendarExportParams,
        ActionType.CALENDAR_RESCHEDULE.value: CalendarRescheduleParams,
        ActionType.TASK_CREATE.value: TaskCreateParams,
        ActionType.TASK_COMPLETE.value: TaskCompleteParams,
        ActionType.TASK_REOPEN.value: TaskReopenParams,
        ActionType.TASK_RENAME.value: TaskRenameParams,
        ActionType.REMINDER_CREATE.value: ReminderCreateParams,
        ActionType.REMINDER_RESCHEDULE.value: ReminderRescheduleParams,
        ActionType.REMINDER_CANCEL.value: ReminderCancelParams,
        ActionType.WHATSAPP_PREPARE.value: WhatsAppPrepareParams,
        ActionType.EMAIL_DRAFT.value: EmailDraftParams,
    }
    cls = model_map.get(type_value)
    if cls is None:
        raise ValueError(f"Unsupported action type: {type_value}")
    return cls.model_validate(payload)  # type: ignore[return-value]


def compute_params_hash(action_type: ActionType | str, params: BaseModel | dict) -> str:
    """Compute a deterministic SHA-256 hash binding approval to exact action parameters."""
    if isinstance(params, BaseModel):
        canonical_dict = params.model_dump(mode="json")
    else:
        canonical_dict = dict(params)
    canonical_dict["action_type"] = action_type.value if isinstance(action_type, ActionType) else action_type
    encoded = json.dumps(canonical_dict, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

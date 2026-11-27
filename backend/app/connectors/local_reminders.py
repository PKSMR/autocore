from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.base import ConnectorExecutionResult
from app.core.security import sanitize_single_line_text
from app.persistence.models import CalendarEvent, ReminderItem
from app.planning.datetime_resolver import get_zoneinfo
from app.schemas.actions import ActionStatus, ActionType, ErrorClassification


class LocalReminderConnector:
    name = "local_reminder"
    supported_action_types = (ActionType.REMINDER_CREATE,)
    required_capability = "local_reminders"
    required_permission = "reminders.write.local"
    requires_confirmation = True
    risk_level = "low"

    def is_available(self) -> tuple[bool, str]:
        return True, "Local persistent reminder store available (in-app notifications; background OS push unavailable when closed)"

    def execute(
        self,
        db: Session,
        action_id: str,
        plan_id: str,
        params: dict[str, Any],
        resolved_deps: dict[str, dict[str, Any]],
    ) -> ConnectorExecutionResult:
        existing = db.scalars(select(ReminderItem).where(ReminderItem.action_id == action_id)).first()
        if existing is not None:
            return ConnectorExecutionResult(
                final_status=ActionStatus.COMPLETED,
                summary=f"Reminder already configured: '{existing.title}'.",
                external_ref=existing.id,
                payload={"reminder_id": existing.id, "remind_at_utc": existing.remind_at_utc.isoformat()},
            )

        linked_event_id = params.get("linked_event_id")
        linked_task_id = params.get("linked_task_id")

        if not linked_event_id:
            for dep_payload in resolved_deps.values():
                if "event_id" in dep_payload:
                    linked_event_id = dep_payload["event_id"]
                    break
        if not linked_task_id:
            for dep_payload in resolved_deps.values():
                if "task_id" in dep_payload:
                    linked_task_id = dep_payload["task_id"]
                    break

        remind_raw = params.get("remind_at_utc")
        offset_minutes = params.get("offset_minutes")
        remind_at: datetime | None = None

        if remind_raw:
            remind_at = datetime.fromisoformat(remind_raw) if isinstance(remind_raw, str) else remind_raw
            if remind_at.tzinfo is None:
                remind_at = remind_at.replace(tzinfo=timezone.utc)
            remind_at = remind_at.astimezone(timezone.utc)
        elif linked_event_id and offset_minutes is not None:
            evt = db.get(CalendarEvent, linked_event_id)
            if evt is not None:
                start_utc = evt.start_at_utc
                if start_utc.tzinfo is None:
                    start_utc = start_utc.replace(tzinfo=timezone.utc)
                remind_at = start_utc - timedelta(minutes=int(offset_minutes))

        if remind_at is None:
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary="Cannot configure reminder without a scheduled reminder time.",
                error_code="MISSING_REMINDER_TIME",
                error_message="remind_at_utc could not be resolved.",
                error_classification=ErrorClassification.VALIDATION,
            )

        tz = get_zoneinfo(str(params.get("timezone") or "Asia/Kolkata"))
        title = sanitize_single_line_text(str(params.get("title", "")), 200)

        reminder = ReminderItem(
            action_id=action_id,
            plan_id=plan_id,
            linked_event_id=linked_event_id,
            linked_task_id=linked_task_id,
            title=title,
            remind_at_utc=remind_at,
            timezone=str(tz),
            offset_minutes=int(offset_minutes) if offset_minutes is not None else None,
            status="scheduled",
        )
        db.add(reminder)
        db.flush()

        local_str = remind_at.astimezone(tz).strftime("%d %b %Y, %I:%M %p %Z")
        return ConnectorExecutionResult(
            final_status=ActionStatus.COMPLETED,
            summary=f"Reminder configured for {local_str}: '{reminder.title}'. (Active while AutoCore is open; background OS push is not guaranteed when closed.)",
            external_ref=reminder.id,
            payload={
                "reminder_id": reminder.id,
                "linked_event_id": linked_event_id,
                "linked_task_id": linked_task_id,
                "remind_at_utc": remind_at.isoformat(),
                "timezone": str(tz),
                "offset_minutes": reminder.offset_minutes,
            },
        )

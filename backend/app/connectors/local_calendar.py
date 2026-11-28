from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.base import ConnectorExecutionResult
from app.core.security import sanitize_multiline_text, sanitize_single_line_text
from app.persistence.models import CalendarEvent
from app.planning.datetime_resolver import get_zoneinfo
from app.schemas.actions import ActionStatus, ActionType, ErrorClassification


def _escape_ics_text(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "")
    )


def _format_ics_utc(dt: datetime) -> str:
    utc_dt = dt.astimezone(timezone.utc)
    return utc_dt.strftime("%Y%m%dT%H%M%SZ")


def generate_ics_content(event: CalendarEvent, reminder_minutes: int | None = None) -> str:
    """Build RFC 5545 iCalendar text for export."""
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//AutoCore//Local Calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{_escape_ics_text(event.ics_uid)}",
        f"DTSTAMP:{_format_ics_utc(datetime.now(timezone.utc))}",
        f"DTSTART:{_format_ics_utc(event.start_at_utc)}",
        f"DTEND:{_format_ics_utc(event.end_at_utc)}",
        f"SUMMARY:{_escape_ics_text(event.title)}",
    ]
    if event.location:
        lines.append(f"LOCATION:{_escape_ics_text(event.location)}")
    if event.description:
        lines.append(f"DESCRIPTION:{_escape_ics_text(event.description)}")
    if reminder_minutes is not None and reminder_minutes >= 0:
        lines.extend([
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:Reminder: {_escape_ics_text(event.title)}",
            f"TRIGGER:-PT{int(reminder_minutes)}M",
            "END:VALARM",
        ])
    lines.extend(["END:VEVENT", "END:VCALENDAR"])
    return "\r\n".join(lines) + "\r\n"


class LocalCalendarConnector:
    name = "local_calendar"
    supported_action_types = (ActionType.CALENDAR_CREATE_EVENT,)
    required_capability = "local_calendar"
    required_permission = "calendar.write.local"
    requires_confirmation = True
    risk_level = "low"

    def is_available(self) -> tuple[bool, str]:
        return True, "Local SQLite calendar available"

    def execute(
        self,
        db: Session,
        action_id: str,
        plan_id: str,
        params: dict[str, Any],
        resolved_deps: dict[str, dict[str, Any]],
    ) -> ConnectorExecutionResult:
        # Idempotency: check if event already exists for this action_id
        existing = db.scalars(select(CalendarEvent).where(CalendarEvent.action_id == action_id)).first()
        if existing is not None:
            return ConnectorExecutionResult(
                final_status=ActionStatus.COMPLETED,
                summary=f"Internal calendar event already created: {existing.title}.",
                external_ref=existing.id,
                payload={"event_id": existing.id, "ics_uid": existing.ics_uid, "storage": "local_sqlite"},
            )

        start_raw = params.get("start_at_utc")
        if not start_raw:
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary="Cannot create calendar event without a resolved start date and time.",
                error_code="MISSING_START_TIME",
                error_message="Event start time is missing.",
                error_classification=ErrorClassification.VALIDATION,
            )

        start_at = datetime.fromisoformat(start_raw) if isinstance(start_raw, str) else start_raw
        if start_at.tzinfo is None:
            start_at = start_at.replace(tzinfo=timezone.utc)
        start_at = start_at.astimezone(timezone.utc)

        duration = int(params.get("duration_minutes") or 60)
        end_raw = params.get("end_at_utc")
        if end_raw:
            end_at = datetime.fromisoformat(end_raw) if isinstance(end_raw, str) else end_raw
            if end_at.tzinfo is None:
                end_at = end_at.replace(tzinfo=timezone.utc)
            end_at = end_at.astimezone(timezone.utc)
        else:
            end_at = start_at + timedelta(minutes=duration)

        if end_at <= start_at:
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary="Invalid calendar event interval: end time must be after start time.",
                error_code="INVALID_INTERVAL",
                error_message="end_at_utc must be after start_at_utc.",
                error_classification=ErrorClassification.VALIDATION,
            )

        tz_name = str(params.get("timezone") or "Asia/Kolkata")
        tz = get_zoneinfo(tz_name)
        title = sanitize_single_line_text(str(params.get("title", "")), 200)
        location = sanitize_single_line_text(str(params["location"]), 200) if params.get("location") else None
        description = sanitize_multiline_text(str(params["description"]), 2000) if params.get("description") else None

        event = CalendarEvent(
            action_id=action_id,
            title=title,
            start_at_utc=start_at,
            end_at_utc=end_at,
            timezone=str(tz),
            location=location,
            description=description,
            ics_uid=f"{uuid4().hex}@autocore.local",
        )
        db.add(event)
        db.flush()

        local_str = start_at.astimezone(tz).strftime("%d %b %Y, %I:%M %p %Z")
        return ConnectorExecutionResult(
            final_status=ActionStatus.COMPLETED,
            summary=f"Internal calendar event created: '{event.title}' on {local_str}. (Stored locally; not booked with an external clinic or provider.)",
            external_ref=event.id,
            payload={
                "event_id": event.id,
                "ics_uid": event.ics_uid,
                "start_at_utc": start_at.isoformat(),
                "end_at_utc": end_at.isoformat(),
                "timezone": str(tz),
                "storage": "local_sqlite",
                "ics_export_url": f"/api/v1/calendar/events/{event.id}/ics",
            },
        )


class LocalCalendarExportConnector:
    name = "local_calendar_export"
    supported_action_types = (ActionType.CALENDAR_EXPORT_ICS,)
    required_capability = "local_calendar"
    required_permission = "calendar.export.ics"
    requires_confirmation = False
    risk_level = "low"

    def is_available(self) -> tuple[bool, str]:
        return True, "iCalendar (.ics) export available"

    def execute(
        self,
        db: Session,
        action_id: str,
        plan_id: str,
        params: dict[str, Any],
        resolved_deps: dict[str, dict[str, Any]],
    ) -> ConnectorExecutionResult:
        event_id = params.get("event_id")
        if not event_id:
            for dep_payload in resolved_deps.values():
                if "event_id" in dep_payload:
                    event_id = dep_payload["event_id"]
                    break

        if not event_id and params.get("title"):
            q_title = str(params["title"]).strip().lower()
            if q_title:
                from sqlalchemy import desc, select
                candidates = list(db.scalars(select(CalendarEvent).order_by(desc(CalendarEvent.created_at))).all())
                matched = next((ev for ev in candidates if q_title in ev.title.lower() or ev.title.lower() in q_title), None)
                if matched is not None:
                    event_id = matched.id

        if not event_id:
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary="No calendar event was available to export as .ics.",
                error_code="EVENT_NOT_FOUND",
                error_message="Missing target event_id for .ics export.",
                error_classification=ErrorClassification.VALIDATION,
            )

        event = db.get(CalendarEvent, event_id)
        if not event:
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary="Target calendar event was not found for .ics export.",
                error_code="EVENT_NOT_FOUND",
                error_message=f"CalendarEvent {event_id} not found.",
                error_classification=ErrorClassification.VALIDATION,
            )

        ics_text = generate_ics_content(event)
        return ConnectorExecutionResult(
            final_status=ActionStatus.AWAITING_USER_ACTION,
            summary=f"Calendar .ics file prepared for '{event.title}'. Ready to import into an external calendar app.",
            external_ref=event.id,
            payload={
                "event_id": event.id,
                "ics_filename": f"autocore-{event.id}.ics",
                "ics_content": ics_text,
                "ics_download_url": f"/api/v1/calendar/events/{event.id}/ics",
                "classification": "ready_to_import",
            },
        )

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.connectors.base import ConnectorExecutionResult
from app.core.security import sanitize_multiline_text, sanitize_single_line_text
from app.persistence.models import CalendarEvent, ReminderItem
from app.planning.datetime_resolver import get_zoneinfo
from app.schemas.actions import ActionStatus, ActionType, ErrorClassification

_UNSAFE_ICS_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_UID_STRIP_RE = re.compile(r"[\r\n\x00-\x1f\x7f]+")


def _ensure_utc(dt: datetime) -> datetime:
    """Normalize naive SQLite datetimes as UTC and convert timezone-aware datetimes to UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _escape_ics_text(value: str) -> str:
    """Escape RFC 5545 TEXT values and neutralize CR/LF/control-char property injection."""
    cleaned = _UNSAFE_ICS_CTRL_RE.sub("", value)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    return (
        cleaned.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def _sanitize_ics_uid(value: str | None, fallback_id: str | None = None) -> str:
    """Sanitize UID to prevent CR/LF/property injection while preserving stable identifiers."""
    cleaned = _UID_STRIP_RE.sub("", value or "").strip()
    if not cleaned:
        cleaned = f"{fallback_id or uuid4().hex}@autocore.local"
    return cleaned.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")


def _fold_ics_line(line: str, max_octets: int = 75) -> str:
    """Fold an iCalendar content line at <= 75 UTF-8 octets per RFC 5545 Section 3.1."""
    if len(line.encode("utf-8")) <= max_octets:
        return line

    parts: list[str] = []
    current: list[str] = []
    current_bytes = 0
    limit = max_octets
    for ch in line:
        ch_bytes = len(ch.encode("utf-8"))
        if current_bytes + ch_bytes > limit and current:
            parts.append("".join(current))
            current = [ch]
            current_bytes = ch_bytes
            limit = max_octets - 1
        else:
            current.append(ch)
            current_bytes += ch_bytes
    if current:
        parts.append("".join(current))
    return "\r\n ".join(parts)


def _format_ics_utc(dt: datetime) -> str:
    return _ensure_utc(dt).strftime("%Y%m%dT%H%M%SZ")


def find_calendar_conflicts(
    db: Session,
    start_at_utc: datetime,
    end_at_utc: datetime,
    exclude_event_id: str | None = None,
) -> list[CalendarEvent]:
    """Find confirmed/non-cancelled calendar events overlapping [start_at_utc, end_at_utc)."""
    start_utc = _ensure_utc(start_at_utc)
    end_utc = _ensure_utc(end_at_utc)
    if end_utc <= start_utc:
        return []

    stmt = select(CalendarEvent).where(CalendarEvent.status != "cancelled").order_by(CalendarEvent.start_at_utc)
    if exclude_event_id:
        stmt = stmt.where(CalendarEvent.id != exclude_event_id)

    candidates = list(db.scalars(stmt).all())
    conflicts: list[CalendarEvent] = []
    for ev in candidates:
        ev_start = _ensure_utc(ev.start_at_utc)
        ev_end = _ensure_utc(ev.end_at_utc)
        if ev_start < end_utc and ev_end > start_utc:
            conflicts.append(ev)
    return conflicts


def generate_ics_content(event: CalendarEvent, reminder_minutes: int | None = None) -> str:
    """Build RFC 5545 iCalendar text for export."""
    uid = _sanitize_ics_uid(event.ics_uid, fallback_id=getattr(event, "id", None))
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//AutoCore//Local Calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{uid}",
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
    folded = [_fold_ics_line(line) for line in lines]
    return "\r\n".join(folded) + "\r\n"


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
            start_utc = _ensure_utc(existing.start_at_utc)
            end_utc = _ensure_utc(existing.end_at_utc)
            return ConnectorExecutionResult(
                final_status=ActionStatus.COMPLETED,
                summary=f"Internal calendar event already created: {existing.title}.",
                external_ref=existing.id,
                payload={
                    "event_id": existing.id,
                    "ics_uid": existing.ics_uid,
                    "start_at_utc": start_utc.isoformat(),
                    "end_at_utc": end_utc.isoformat(),
                    "timezone": existing.timezone,
                    "storage": "local_sqlite",
                    "ics_export_url": f"/api/v1/calendar/events/{existing.id}/ics",
                },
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
        start_at = _ensure_utc(start_at)

        duration = int(params.get("duration_minutes") or 60)
        end_raw = params.get("end_at_utc")
        if end_raw:
            end_at = datetime.fromisoformat(end_raw) if isinstance(end_raw, str) else end_raw
            end_at = _ensure_utc(end_at)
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

        conflicts = find_calendar_conflicts(db, start_at, end_at)

        event = CalendarEvent(
            action_id=action_id,
            title=title,
            start_at_utc=start_at,
            end_at_utc=end_at,
            timezone=str(tz),
            location=location,
            description=description,
            ics_uid=f"{uuid4().hex}@autocore.local",
            status="confirmed",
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
                "conflicts": [
                    {
                        "event_id": c.id,
                        "title": c.title,
                        "start_at_utc": _ensure_utc(c.start_at_utc).isoformat(),
                        "end_at_utc": _ensure_utc(c.end_at_utc).isoformat(),
                    }
                    for c in conflicts
                ],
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
                candidates = list(
                    db.scalars(
                        select(CalendarEvent)
                        .where(CalendarEvent.status != "cancelled")
                        .order_by(desc(CalendarEvent.created_at))
                    ).all()
                )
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

        linked_rem = db.scalars(select(ReminderItem).where(ReminderItem.linked_event_id == event.id)).first()
        ics_text = generate_ics_content(
            event,
            reminder_minutes=linked_rem.offset_minutes if linked_rem else None,
        )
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


class LocalCalendarRescheduleConnector:
    name = "local_calendar_reschedule"
    supported_action_types = (ActionType.CALENDAR_RESCHEDULE,)
    required_capability = "local_calendar"
    required_permission = "calendar.write.local"
    requires_confirmation = True
    risk_level = "low"

    def is_available(self) -> tuple[bool, str]:
        return True, "Local SQLite calendar reschedule available"

    def execute(
        self,
        db: Session,
        action_id: str,
        plan_id: str,
        params: dict[str, Any],
        resolved_deps: dict[str, dict[str, Any]],
    ) -> ConnectorExecutionResult:
        event_id = params.get("event_id")
        event: CalendarEvent | None = db.get(CalendarEvent, event_id) if event_id else None

        if event is None and params.get("event_title_query"):
            q = str(params["event_title_query"]).strip().lower()
            candidates = list(
                db.scalars(
                    select(CalendarEvent)
                    .where(CalendarEvent.status != "cancelled")
                    .order_by(CalendarEvent.start_at_utc)
                ).all()
            )
            matches = [ev for ev in candidates if q in ev.title.lower()]
            if len(matches) == 1:
                event = matches[0]
            elif len(matches) > 1:
                return ConnectorExecutionResult(
                    final_status=ActionStatus.FAILED,
                    summary="Multiple active calendar events match that name. Please select the exact event.",
                    error_code="AMBIGUOUS_EVENT",
                    error_message="Multiple events matched event_title_query.",
                    error_classification=ErrorClassification.VALIDATION,
                )

        if event is None or event.status == "cancelled":
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary="Could not find an active calendar event to reschedule.",
                error_code="EVENT_NOT_FOUND",
                error_message="Target calendar event not found or already cancelled.",
                error_classification=ErrorClassification.VALIDATION,
            )

        start_raw = params.get("new_start_at_utc")
        if not start_raw:
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary="Cannot reschedule calendar event without a new start time.",
                error_code="MISSING_START_TIME",
                error_message="new_start_at_utc is required.",
                error_classification=ErrorClassification.VALIDATION,
            )

        new_start = datetime.fromisoformat(start_raw) if isinstance(start_raw, str) else start_raw
        new_start = _ensure_utc(new_start)

        end_raw = params.get("new_end_at_utc")
        duration_minutes = params.get("duration_minutes")
        if end_raw:
            new_end = datetime.fromisoformat(end_raw) if isinstance(end_raw, str) else end_raw
            new_end = _ensure_utc(new_end)
        elif duration_minutes is not None:
            new_end = new_start + timedelta(minutes=int(duration_minutes))
        else:
            existing_dur = _ensure_utc(event.end_at_utc) - _ensure_utc(event.start_at_utc)
            if existing_dur <= timedelta(0):
                existing_dur = timedelta(minutes=60)
            new_end = new_start + existing_dur

        if new_end <= new_start:
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary="Invalid calendar event interval: end time must be after start time.",
                error_code="INVALID_INTERVAL",
                error_message="new_end_at_utc must be after new_start_at_utc.",
                error_classification=ErrorClassification.VALIDATION,
            )

        tz_name = str(params.get("timezone") or event.timezone or "Asia/Kolkata")
        tz = get_zoneinfo(tz_name)
        conflicts = find_calendar_conflicts(db, new_start, new_end, exclude_event_id=event.id)

        event.start_at_utc = new_start
        event.end_at_utc = new_end
        event.timezone = str(tz)

        linked_rems = list(
            db.scalars(
                select(ReminderItem).where(
                    ReminderItem.linked_event_id == event.id,
                    ReminderItem.status == "scheduled",
                )
            ).all()
        )
        for rem in linked_rems:
            if rem.offset_minutes is not None:
                rem.remind_at_utc = new_start - timedelta(minutes=int(rem.offset_minutes))
                rem.timezone = str(tz)

        db.flush()

        local_str = new_start.astimezone(tz).strftime("%d %b %Y, %I:%M %p %Z")
        return ConnectorExecutionResult(
            final_status=ActionStatus.COMPLETED,
            summary=f"Internal calendar event rescheduled: '{event.title}' to {local_str}.",
            external_ref=event.id,
            payload={
                "event_id": event.id,
                "title": event.title,
                "start_at_utc": new_start.isoformat(),
                "end_at_utc": new_end.isoformat(),
                "timezone": str(tz),
                "conflicts": [
                    {
                        "event_id": c.id,
                        "title": c.title,
                        "start_at_utc": _ensure_utc(c.start_at_utc).isoformat(),
                        "end_at_utc": _ensure_utc(c.end_at_utc).isoformat(),
                    }
                    for c in conflicts
                ],
            },
        )

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.persistence.models import CalendarEvent, ReminderItem, TaskItem
from app.planning.datetime_resolver import get_zoneinfo


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _dedupe_by_id(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for item in items:
        item_id = item["id"]
        if item_id not in seen:
            seen.add(item_id)
            out.append(item)
    return out


def build_daily_briefing(
    db: Session,
    timezone_name: str = "Asia/Kolkata",
    language: str = "en",
    reference_now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Build a truthful daily briefing with today's appointments, next event, tasks, and reminders."""
    tz = get_zoneinfo(timezone_name)
    ref_utc = _ensure_utc(reference_now_utc) if reference_now_utc else datetime.now(timezone.utc)
    local_now = ref_utc.astimezone(tz)
    today_local = local_now.date()

    today_start_utc = datetime.combine(today_local, time.min, tzinfo=tz).astimezone(timezone.utc)
    tomorrow_start_utc = datetime.combine(today_local + timedelta(days=1), time.min, tzinfo=tz).astimezone(timezone.utc)

    # 1. Today's appointments (active/confirmed overlapping today's local window)
    events_today_rows = list(
        db.scalars(
            select(CalendarEvent)
            .where(
                CalendarEvent.status != "cancelled",
                CalendarEvent.start_at_utc < tomorrow_start_utc,
                CalendarEvent.end_at_utc > today_start_utc,
            )
            .order_by(CalendarEvent.start_at_utc)
        ).all()
    )
    appointments_today = _dedupe_by_id(
        [
            {
                "id": ev.id,
                "title": ev.title,
                "start_at_utc": _ensure_utc(ev.start_at_utc).isoformat(),
                "end_at_utc": _ensure_utc(ev.end_at_utc).isoformat(),
                "local_time": _ensure_utc(ev.start_at_utc).astimezone(tz).strftime("%I:%M %p").lstrip("0"),
                "location": ev.location,
                "status": ev.status,
                "link": f"/api/v1/calendar/events/{ev.id}",
            }
            for ev in events_today_rows
        ]
    )

    # 2. Next upcoming event (from ref_utc onwards)
    next_event_row = db.scalars(
        select(CalendarEvent)
        .where(
            CalendarEvent.status != "cancelled",
            CalendarEvent.start_at_utc >= ref_utc,
        )
        .order_by(CalendarEvent.start_at_utc)
        .limit(1)
    ).first()
    next_upcoming_event: dict[str, Any] | None = None
    if next_event_row is not None:
        ns_utc = _ensure_utc(next_event_row.start_at_utc)
        next_upcoming_event = {
            "id": next_event_row.id,
            "title": next_event_row.title,
            "start_at_utc": ns_utc.isoformat(),
            "end_at_utc": _ensure_utc(next_event_row.end_at_utc).isoformat(),
            "local_time": ns_utc.astimezone(tz).strftime("%d %b, %I:%M %p"),
            "location": next_event_row.location,
            "link": f"/api/v1/calendar/events/{next_event_row.id}",
        }

    # 3. Due or overdue pending tasks (due before end of today local time)
    task_rows = list(
        db.scalars(
            select(TaskItem)
            .where(
                TaskItem.status == "pending",
                TaskItem.due_at_utc.is_not(None),
                TaskItem.due_at_utc < tomorrow_start_utc,
            )
            .order_by(TaskItem.due_at_utc)
        ).all()
    )
    due_tasks = _dedupe_by_id(
        [
            {
                "id": t.id,
                "title": t.title,
                "due_at_utc": _ensure_utc(t.due_at_utc).isoformat(),  # type: ignore[arg-type]
                "is_overdue": _ensure_utc(t.due_at_utc) < ref_utc,  # type: ignore[arg-type]
                "status": t.status,
                "link": f"/api/v1/tasks/{t.id}",
            }
            for t in task_rows
        ]
    )
    overdue_tasks = [t for t in due_tasks if t["is_overdue"]]

    # 4. Upcoming or overdue scheduled reminders (before end of today local time)
    rem_rows = list(
        db.scalars(
            select(ReminderItem)
            .where(
                ReminderItem.status == "scheduled",
                ReminderItem.remind_at_utc < tomorrow_start_utc,
            )
            .order_by(ReminderItem.remind_at_utc)
        ).all()
    )
    reminders = _dedupe_by_id(
        [
            {
                "id": r.id,
                "title": r.title,
                "remind_at_utc": _ensure_utc(r.remind_at_utc).isoformat(),
                "local_time": _ensure_utc(r.remind_at_utc).astimezone(tz).strftime("%I:%M %p").lstrip("0"),
                "is_overdue": _ensure_utc(r.remind_at_utc) <= ref_utc,
                "status": r.status,
                "link": f"/api/v1/reminders/{r.id}",
            }
            for r in rem_rows
        ]
    )
    overdue_reminders = [r for r in reminders if r["is_overdue"]]

    appt_n = len(appointments_today)
    task_n = len(due_tasks)
    overdue_task_n = len(overdue_tasks)
    rem_n = len(reminders)
    overdue_rem_n = len(overdue_reminders)

    if appt_n == 0 and task_n == 0 and rem_n == 0:
        if next_upcoming_event:
            summary_en = (
                f"Your schedule is clear for today ({today_local.isoformat()}). "
                f"Next upcoming event: {next_upcoming_event['title']} on {next_upcoming_event['local_time']}."
            )
            summary_hi = (
                f"आज ({today_local.isoformat()}) के लिए आपका शेड्यूल खाली है। "
                f"अगला कार्यक्रम: {next_upcoming_event['title']} ({next_upcoming_event['local_time']})।"
            )
        else:
            summary_en = f"Your schedule is clear for today ({today_local.isoformat()}) with no due tasks or reminders."
            summary_hi = f"आज ({today_local.isoformat()}) के लिए आपका शेड्यूल खाली है, कोई बकाया कार्य या रिमाइंडर नहीं है।"
    else:
        en_parts = [
            f"{appt_n} appointment(s) today",
            f"{task_n} due task(s)" + (f" ({overdue_task_n} overdue)" if overdue_task_n else ""),
            f"{rem_n} reminder(s)" + (f" ({overdue_rem_n} overdue)" if overdue_rem_n else ""),
        ]
        next_en = (
            f" Next up: {next_upcoming_event['title']} at {next_upcoming_event['local_time']}."
            if next_upcoming_event
            else ""
        )
        summary_en = f"Daily briefing for {today_local.isoformat()}: " + ", ".join(en_parts) + "." + next_en

        hi_parts = [
            f"आज {appt_n} कार्यक्रम",
            f"{task_n} कार्य" + (f" ({overdue_task_n} बकाया)" if overdue_task_n else ""),
            f"{rem_n} रिमाइंडर" + (f" ({overdue_rem_n} बकाया)" if overdue_rem_n else ""),
        ]
        next_hi = (
            f" अगला कार्यक्रम: {next_upcoming_event['title']} ({next_upcoming_event['local_time']})।"
            if next_upcoming_event
            else "।"
        )
        summary_hi = f"{today_local.isoformat()} का दैनिक ब्रीफिंग: " + ", ".join(hi_parts) + next_hi

    lang_norm = (language or "en").strip().lower()
    return {
        "date_local": today_local.isoformat(),
        "timezone": str(tz),
        "language": lang_norm,
        "appointments_today": appointments_today,
        "next_upcoming_event": next_upcoming_event,
        "due_tasks": due_tasks,
        "overdue_tasks": overdue_tasks,
        "reminders": reminders,
        "overdue_reminders": overdue_reminders,
        "counts": {
            "appointments_today": appt_n,
            "due_tasks": task_n,
            "overdue_tasks": overdue_task_n,
            "reminders": rem_n,
            "overdue_reminders": overdue_rem_n,
        },
        "summary_en": summary_en,
        "summary_hi": summary_hi,
        "summary": summary_hi if lang_norm == "hi" else summary_en,
    }

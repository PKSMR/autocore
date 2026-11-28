"""Read-only personal-data retrieval with pre-limit SQL filtering and accurate bilingual summaries.

Date scope semantics:
- ``today``: Local calendar day ``[local_midnight, next_local_midnight)`` in ``timezone_name``.
- ``tomorrow``: Next local calendar day ``[tomorrow_midnight, day_after_midnight)``.
- ``this_week``: Rolling 7-day window ``[today_local_midnight, today_local_midnight + 7 days)``.
- ``upcoming``: Active/scheduled items from ``reference_now_utc`` onward (calendar events ending
  at or after ``reference_now_utc``; pending tasks with no due date or ``due_at_utc >= reference_now_utc``;
  scheduled reminders with ``remind_at_utc >= reference_now_utc``).
- ``overdue``: Active items past their target time relative to ``reference_now_utc`` (pending tasks
  with ``due_at_utc < reference_now_utc``; scheduled reminders with ``remind_at_utc <= reference_now_utc``;
  calendar events with ``end_at_utc < reference_now_utc``).
- ``past``: Completed or past items prior to ``reference_now_utc``.
- ``recent``: Unwindowed recency-ordered view (``updated_at DESC, created_at DESC`` for calendar/tasks/reminders;
  ``created_at DESC`` for drafts/history) bounded by ``limit`` so newest records surface first.
- ``all``: All non-cancelled records ordered chronologically (or newest-first for drafts/history).
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import desc, false, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import ValidationDomainError
from app.core.security import sanitize_single_line_text
from app.persistence.models import (
    CalendarEvent,
    CommunicationDraft,
    Plan,
    ReminderItem,
    TaskItem,
)
from app.planning.datetime_resolver import get_zoneinfo

SUPPORTED_QUERY_TYPES = frozenset({"calendar", "tasks", "reminders", "drafts", "history"})
SUPPORTED_DATE_SCOPES = frozenset(
    {"today", "tomorrow", "this_week", "upcoming", "overdue", "past", "recent", "all"}
)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _compute_window(
    date_scope: str,
    tz_name: str,
    ref_utc: datetime,
) -> tuple[datetime | None, datetime | None]:
    tz = get_zoneinfo(tz_name)
    local_today = ref_utc.astimezone(tz).date()
    today_start = datetime.combine(local_today, time.min, tzinfo=tz).astimezone(UTC)
    tomorrow_start = datetime.combine(local_today + timedelta(days=1), time.min, tzinfo=tz).astimezone(UTC)
    day_after_start = datetime.combine(local_today + timedelta(days=2), time.min, tzinfo=tz).astimezone(UTC)
    week_end = datetime.combine(local_today + timedelta(days=7), time.min, tzinfo=tz).astimezone(UTC)

    if date_scope == "today":
        return today_start, tomorrow_start
    if date_scope == "tomorrow":
        return tomorrow_start, day_after_start
    if date_scope == "this_week":
        return today_start, week_end
    return None, None


def _build_bilingual_summary(
    query_type: str,
    date_scope: str,
    items: list[dict[str, Any]],
    *,
    total_count: int,
    returned_count: int,
    has_more: bool,
) -> tuple[str, str]:
    scope_en = {
        "today": "for today",
        "tomorrow": "for tomorrow",
        "this_week": "for this week",
        "upcoming": "upcoming",
        "overdue": "overdue",
        "past": "from the past",
        "recent": "recent",
        "all": "",
    }.get(date_scope, "")
    scope_hi = {
        "today": "आज के लिए",
        "tomorrow": "कल के लिए",
        "this_week": "इस सप्ताह के लिए",
        "upcoming": "आगामी",
        "overdue": "बकाया",
        "past": "पिछले",
        "recent": "हाल के",
        "all": "",
    }.get(date_scope, "")

    labels_en = {
        "calendar": ("calendar event", "calendar events"),
        "tasks": ("task", "tasks"),
        "reminders": ("reminder", "reminders"),
        "drafts": ("communication draft", "communication drafts"),
        "history": ("plan record", "plan records"),
    }
    labels_hi = {
        "calendar": "कैलेंडर कार्यक्रम",
        "tasks": "कार्य",
        "reminders": "रिमाइंडर",
        "drafts": "संदेश ड्राफ्ट",
        "history": "योजना रिकॉर्ड",
    }

    sing_en, plur_en = labels_en[query_type]
    noun_hi = labels_hi[query_type]

    if total_count == 0 or returned_count == 0:
        suffix_en = f" {scope_en}" if scope_en else ""
        prefix_hi = f"{scope_hi} " if scope_hi else ""
        return (
            f"No {plur_en} found{suffix_en}.",
            f"कोई {prefix_hi}{noun_hi} नहीं मिला।",
        )

    titles = ", ".join(str(item.get("title") or item.get("summary") or item["id"]) for item in items[:3])
    suffix_en = f" {scope_en}" if scope_en else ""
    prefix_hi = f"{scope_hi} " if scope_hi else ""

    if has_more:
        remaining = total_count - returned_count
        return (
            f"Showing {returned_count} of {total_count} matching {plur_en}{suffix_en}: {titles} (+{remaining} more).",
            f"{prefix_hi}कुल {total_count} में से {returned_count} {noun_hi} दिखा रहे हैं: {titles} (+{remaining} और)।",
        )

    noun_en = sing_en if total_count == 1 else plur_en
    more = f" (+{returned_count - 3} more)" if returned_count > 3 else ""
    return (
        f"Found {total_count} {noun_en}{suffix_en}: {titles}{more}.",
        f"{prefix_hi}{total_count} {noun_hi} मिले: {titles}{more}।",
    )


def query_personal_data(
    db: Session,
    query_type: str,
    date_scope: str = "all",
    search_text: str | None = None,
    timezone_name: str = "Asia/Kolkata",
    limit: int = 20,
    reference_now_utc: datetime | None = None,
    status_filter: str | None = None,
    channel_filter: str | None = None,
) -> dict[str, Any]:
    """Run read-only personal-data retrieval with pre-limit SQL filtering and zero fabrication."""
    qtype = (query_type or "").strip().lower()
    if qtype not in SUPPORTED_QUERY_TYPES:
        raise ValidationDomainError(
            f"Unsupported query_type '{query_type}'. Expected one of: {', '.join(sorted(SUPPORTED_QUERY_TYPES))}."
        )

    scope = (date_scope or "all").strip().lower()
    if scope not in SUPPORTED_DATE_SCOPES:
        raise ValidationDomainError(
            f"Unsupported date_scope '{date_scope}'. Expected one of: {', '.join(sorted(SUPPORTED_DATE_SCOPES))}."
        )

    tz = get_zoneinfo(timezone_name)
    ref_utc = _ensure_utc(reference_now_utc) if reference_now_utc else datetime.now(UTC)
    bounded_limit = max(1, min(int(limit), 100))
    clean_search = sanitize_single_line_text(search_text, 120) if search_text else None
    clean_status = (sanitize_single_line_text(status_filter, 32).lower() or None) if status_filter else None
    clean_channel = (sanitize_single_line_text(channel_filter, 32).lower() or None) if channel_filter else None
    like_pat = f"%{_escape_like(clean_search)}%" if clean_search else None
    win_start, win_end = _compute_window(scope, str(tz), ref_utc)

    items: list[dict[str, Any]] = []
    total_count = 0

    if qtype == "calendar":
        stmt = select(CalendarEvent)
        if clean_status == "cancelled":
            stmt = stmt.where(CalendarEvent.status == "cancelled")
        else:
            stmt = stmt.where(CalendarEvent.status != "cancelled")
            if clean_status == "overdue":
                stmt = stmt.where(CalendarEvent.end_at_utc < ref_utc)
            elif clean_status:
                stmt = stmt.where(CalendarEvent.status == clean_status)
        if clean_channel:
            stmt = stmt.where(false())
        if win_start is not None and win_end is not None:
            stmt = stmt.where(CalendarEvent.start_at_utc < win_end, CalendarEvent.end_at_utc > win_start)
        elif scope == "upcoming":
            stmt = stmt.where(CalendarEvent.end_at_utc >= ref_utc)
        elif scope in {"past", "overdue"}:
            stmt = stmt.where(CalendarEvent.end_at_utc < ref_utc)
        if like_pat:
            stmt = stmt.where(
                or_(
                    CalendarEvent.title.ilike(like_pat, escape="\\"),
                    CalendarEvent.location.ilike(like_pat, escape="\\"),
                    CalendarEvent.description.ilike(like_pat, escape="\\"),
                )
            )
        total_count = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        ordered = (
            stmt.order_by(desc(CalendarEvent.updated_at), desc(CalendarEvent.created_at), CalendarEvent.id.asc())
            if scope == "recent"
            else stmt.order_by(CalendarEvent.start_at_utc.asc(), CalendarEvent.id.asc())
        )
        rows = list(db.scalars(ordered.limit(bounded_limit)).all())
        for ev in rows:
            s_utc = _ensure_utc(ev.start_at_utc)
            e_utc = _ensure_utc(ev.end_at_utc)
            items.append(
                {
                    "id": ev.id,
                    "type": "calendar_event",
                    "title": ev.title,
                    "start_at_utc": s_utc.isoformat(),
                    "end_at_utc": e_utc.isoformat(),
                    "timezone": ev.timezone,
                    "location": ev.location,
                    "status": ev.status,
                    "link": f"/api/v1/calendar/events/{ev.id}",
                    "ics_url": f"/api/v1/calendar/events/{ev.id}/ics",
                }
            )

    elif qtype == "tasks":
        stmt = select(TaskItem)
        if clean_status == "cancelled":
            stmt = stmt.where(TaskItem.status == "cancelled")
        else:
            stmt = stmt.where(TaskItem.status != "cancelled")
            if clean_status == "overdue":
                stmt = stmt.where(
                    TaskItem.status == "pending",
                    TaskItem.due_at_utc.is_not(None),
                    TaskItem.due_at_utc < ref_utc,
                )
            elif clean_status:
                stmt = stmt.where(TaskItem.status == clean_status)
        if clean_channel:
            stmt = stmt.where(false())
        if win_start is not None and win_end is not None:
            stmt = stmt.where(
                TaskItem.due_at_utc.is_not(None),
                TaskItem.due_at_utc >= win_start,
                TaskItem.due_at_utc < win_end,
            )
        elif scope == "upcoming":
            stmt = stmt.where(
                TaskItem.status == "pending",
                or_(TaskItem.due_at_utc.is_(None), TaskItem.due_at_utc >= ref_utc),
            )
        elif scope == "overdue":
            stmt = stmt.where(
                TaskItem.status == "pending",
                TaskItem.due_at_utc.is_not(None),
                TaskItem.due_at_utc < ref_utc,
            )
        elif scope == "past":
            stmt = stmt.where(
                or_(
                    TaskItem.status == "completed",
                    TaskItem.due_at_utc < ref_utc,
                )
            )
        if like_pat:
            stmt = stmt.where(
                or_(
                    TaskItem.title.ilike(like_pat, escape="\\"),
                    TaskItem.description.ilike(like_pat, escape="\\"),
                )
            )
        total_count = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        ordered = (
            stmt.order_by(desc(TaskItem.updated_at), desc(TaskItem.created_at), TaskItem.id.asc())
            if scope == "recent"
            else stmt.order_by(TaskItem.due_at_utc.asc().nulls_last(), desc(TaskItem.created_at), TaskItem.id.asc())
        )
        rows = list(db.scalars(ordered.limit(bounded_limit)).all())
        for t in rows:
            items.append(
                {
                    "id": t.id,
                    "type": "task",
                    "title": t.title,
                    "description": t.description,
                    "due_at_utc": _ensure_utc(t.due_at_utc).isoformat() if t.due_at_utc else None,
                    "timezone": t.timezone,
                    "status": t.status,
                    "completed_at": _ensure_utc(t.completed_at).isoformat() if t.completed_at else None,
                    "link": f"/api/v1/tasks/{t.id}",
                }
            )

    elif qtype == "reminders":
        stmt = select(ReminderItem)
        if clean_status == "cancelled":
            stmt = stmt.where(ReminderItem.status == "cancelled")
        else:
            stmt = stmt.where(ReminderItem.status != "cancelled")
            if clean_status == "overdue":
                stmt = stmt.where(ReminderItem.status == "scheduled", ReminderItem.remind_at_utc <= ref_utc)
            elif clean_status:
                stmt = stmt.where(ReminderItem.status == clean_status)
        if clean_channel:
            stmt = stmt.where(false())
        if win_start is not None and win_end is not None:
            stmt = stmt.where(
                ReminderItem.remind_at_utc >= win_start,
                ReminderItem.remind_at_utc < win_end,
            )
        elif scope == "upcoming":
            stmt = stmt.where(ReminderItem.status == "scheduled", ReminderItem.remind_at_utc >= ref_utc)
        elif scope == "overdue":
            stmt = stmt.where(ReminderItem.status == "scheduled", ReminderItem.remind_at_utc <= ref_utc)
        elif scope == "past":
            stmt = stmt.where(ReminderItem.remind_at_utc < ref_utc)
        if like_pat:
            stmt = stmt.where(ReminderItem.title.ilike(like_pat, escape="\\"))
        total_count = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        ordered = (
            stmt.order_by(desc(ReminderItem.updated_at), desc(ReminderItem.created_at), ReminderItem.id.asc())
            if scope == "recent"
            else stmt.order_by(ReminderItem.remind_at_utc.asc(), ReminderItem.id.asc())
        )
        rows = list(db.scalars(ordered.limit(bounded_limit)).all())
        for r in rows:
            items.append(
                {
                    "id": r.id,
                    "type": "reminder",
                    "title": r.title,
                    "remind_at_utc": _ensure_utc(r.remind_at_utc).isoformat(),
                    "timezone": r.timezone,
                    "offset_minutes": r.offset_minutes,
                    "linked_event_id": r.linked_event_id,
                    "linked_task_id": r.linked_task_id,
                    "status": r.status,
                    "link": f"/api/v1/reminders/{r.id}",
                }
            )

    elif qtype == "drafts":
        stmt = select(CommunicationDraft)
        if clean_channel:
            stmt = stmt.where(CommunicationDraft.channel == clean_channel)
        if clean_status == "overdue":
            stmt = stmt.where(CommunicationDraft.created_at < ref_utc)
        elif clean_status:
            stmt = stmt.where(CommunicationDraft.status == clean_status)
        if win_start is not None and win_end is not None:
            stmt = stmt.where(CommunicationDraft.created_at >= win_start, CommunicationDraft.created_at < win_end)
        elif scope in {"past", "overdue"}:
            stmt = stmt.where(CommunicationDraft.created_at < ref_utc)
        if like_pat:
            stmt = stmt.where(
                or_(
                    CommunicationDraft.recipient_name.ilike(like_pat, escape="\\"),
                    CommunicationDraft.recipient_address.ilike(like_pat, escape="\\"),
                    CommunicationDraft.subject.ilike(like_pat, escape="\\"),
                    CommunicationDraft.body.ilike(like_pat, escape="\\"),
                )
            )
        total_count = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        rows = list(
            db.scalars(
                stmt.order_by(desc(CommunicationDraft.created_at), CommunicationDraft.id.asc()).limit(bounded_limit)
            ).all()
        )
        for d in rows:
            items.append(
                {
                    "id": d.id,
                    "type": "communication_draft",
                    "title": f"{d.channel.title()} draft to {d.recipient_name}",
                    "channel": d.channel,
                    "recipient_name": d.recipient_name,
                    "recipient_address": d.recipient_address,
                    "subject": d.subject,
                    "status": d.status,
                    "action_url": d.action_url,
                    "created_at": _ensure_utc(d.created_at).isoformat(),
                    "link": f"/api/v1/drafts#{d.id}",
                }
            )

    elif qtype == "history":
        stmt = select(Plan)
        if clean_channel:
            stmt = stmt.where(false())
        if clean_status == "overdue":
            stmt = stmt.where(Plan.created_at < ref_utc)
        elif clean_status:
            stmt = stmt.where(Plan.status == clean_status)
        if win_start is not None and win_end is not None:
            stmt = stmt.where(Plan.created_at >= win_start, Plan.created_at < win_end)
        elif scope in {"past", "overdue"}:
            stmt = stmt.where(Plan.created_at < ref_utc)
        if like_pat:
            stmt = stmt.where(
                or_(
                    Plan.source_transcript.ilike(like_pat, escape="\\"),
                    Plan.summary.ilike(like_pat, escape="\\"),
                )
            )
        total_count = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        rows = list(
            db.scalars(
                stmt.order_by(desc(Plan.created_at), Plan.id.asc()).limit(bounded_limit)
            ).all()
        )
        for p in rows:
            items.append(
                {
                    "id": p.id,
                    "type": "plan",
                    "title": p.summary or p.source_transcript[:100],
                    "source_transcript": p.source_transcript,
                    "status": p.status,
                    "current_version": p.current_version,
                    "created_at": _ensure_utc(p.created_at).isoformat(),
                    "link": f"/api/v1/plans/{p.id}",
                }
            )

    returned_count = len(items)
    has_more = total_count > returned_count
    summary_en, summary_hi = _build_bilingual_summary(
        qtype,
        scope,
        items,
        total_count=total_count,
        returned_count=returned_count,
        has_more=has_more,
    )
    return {
        "query_type": qtype,
        "date_scope": scope,
        "status_filter": clean_status,
        "channel_filter": clean_channel,
        "search_text": clean_search,
        "timezone": str(tz),
        "total_count": total_count,
        "returned_count": returned_count,
        "has_more": has_more,
        "items": items,
        "summary_en": summary_en,
        "summary_hi": summary_hi,
    }

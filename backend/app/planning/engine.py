from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.registry import get_connector_registry
from app.core.config import get_settings
from app.core.errors import PolicyRejectionError, StalePlanVersionError, ValidationDomainError
from app.persistence.models import (
    ActionRecord,
    CalendarEvent,
    ClarificationRecord,
    Contact,
    ConversationSession,
    InstallationPreference,
    Plan,
    PlanRevision,
    ReminderItem,
    TaskItem,
    new_id,
)
from app.planning.datetime_resolver import (
    _check_dst_transition,
    get_zoneinfo,
    normalize_relative_date_expr,
    resolve_date_expression,
    resolve_datetime,
    resolve_time_expression,
)
from app.policy.engine import evaluate_action_policy, invalidate_action_approvals
from app.schemas.actions import ActionStatus, ActionType, PlanStatus, compute_params_hash, validate_action_params
from app.schemas.intelligence import IntelligenceOutput, ProposedActionSpec, ProposedCorrection
from app.services.contacts import resolve_contact_by_query


def validate_and_sort_dag(nodes: list[str], edges: dict[str, list[str]]) -> list[str]:
    """Topological sort using Kahn's algorithm; raises ValidationDomainError on missing refs or cycles."""
    node_set = set(nodes)
    in_degree: dict[str, int] = {n: 0 for n in nodes}
    dependents: dict[str, list[str]] = {n: [] for n in nodes}

    for node, deps in edges.items():
        for dep in deps:
            if dep not in node_set:
                raise ValidationDomainError(f"Action '{node}' depends on unknown action '{dep}'.")
            if dep == node:
                raise ValidationDomainError(f"Action '{node}' cannot depend on itself.")
            in_degree[node] += 1
            dependents[dep].append(node)

    queue = [n for n in nodes if in_degree[n] == 0]
    order: list[str] = []
    while queue:
        curr = queue.pop(0)
        order.append(curr)
        for nxt in dependents[curr]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                queue.append(nxt)

    if len(order) != len(nodes):
        raise ValidationDomainError("Cyclic dependency detected in action plan.")
    return order


_SNAPSHOT_MARKER = " ||SNAPSHOT:"


def _encode_plan_snapshot(plan: Plan) -> str:
    snap: dict[str, Any] = {}
    for a in plan.actions:
        if a.status == ActionStatus.CANCELLED.value:
            continue
        snap[a.id] = {
            "t": a.action_type,
            "p": json.loads(a.params_json or "{}"),
        }
    return json.dumps(snap, sort_keys=True, ensure_ascii=True)


def _format_revision_summary(summary: str, plan: Plan) -> str:
    return f"{summary}{_SNAPSHOT_MARKER}{_encode_plan_snapshot(plan)}"


def _extract_revision_snapshot(change_summary: str | None) -> dict[str, Any] | None:
    if not change_summary or _SNAPSHOT_MARKER not in change_summary:
        return None
    raw = change_summary.split(_SNAPSHOT_MARKER, 1)[1]
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _format_local_dt(dt: datetime, tz_name: str) -> str:
    tz = get_zoneinfo(tz_name)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(tz).strftime("%d %b %Y at %I:%M %p %Z")


def _format_local_time_only(dt: datetime, tz_name: str) -> str:
    tz = get_zoneinfo(tz_name)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(tz).strftime("%I:%M %p").lstrip("0")


def _refresh_action_descriptions(
    action: ActionRecord,
    params: dict[str, Any],
    tz_name: str,
    record_ctx: dict[str, Any] | None = None,
) -> None:
    atype = action.action_type
    if atype == ActionType.CALENDAR_CREATE_EVENT.value:
        title = params.get("title", "Calendar Event")
        action.human_title = f"Add calendar event: {title}"
        if params.get("start_at_utc") and not params.get("time_ambiguous") and not params.get("date_missing"):
            dt = datetime.fromisoformat(str(params["start_at_utc"]))
            action.human_description = f"Create local calendar event '{title}' on {_format_local_dt(dt, tz_name)} ({params.get('duration_minutes', 60)} min)."
        else:
            action.human_description = f"Create local calendar event '{title}' (date/time needs clarification)."
    elif atype == ActionType.CALENDAR_RESCHEDULE.value:
        prev = (record_ctx or {}).get("previous") or {}
        title = prev.get("title") or params.get("event_title_query") or params.get("event_id") or "Calendar Event"
        action.human_title = f"Reschedule event: {title}"
        if params.get("new_start_at_utc") and not params.get("time_ambiguous") and not params.get("date_missing"):
            new_dt = _to_utc_dt(str(params["new_start_at_utc"]))
            if prev.get("start_at_utc"):
                prev_dt = _to_utc_dt(str(prev["start_at_utc"]))
                action.human_description = (
                    f"Reschedule calendar event '{title}' from {_format_local_dt(prev_dt, tz_name)} "
                    f"to {_format_local_dt(new_dt, tz_name)}."
                )
            else:
                action.human_description = f"Reschedule calendar event '{title}' to {_format_local_dt(new_dt, tz_name)}."
        else:
            action.human_description = f"Reschedule calendar event '{title}' (new date/time needs clarification)."
    elif atype == ActionType.REMINDER_CREATE.value:
        title = params.get("title", "Reminder")
        action.human_title = f"Set reminder: {title}"
        if params.get("remind_at_utc") and not params.get("time_ambiguous"):
            dt = datetime.fromisoformat(str(params["remind_at_utc"]))
            offset_note = f" ({params['offset_minutes']} min before)" if params.get("offset_minutes") else ""
            action.human_description = f"Set local reminder '{title}' for {_format_local_dt(dt, tz_name)}{offset_note}."
        else:
            action.human_description = f"Set local reminder '{title}' (time needs clarification)."
    elif atype == ActionType.REMINDER_RESCHEDULE.value:
        prev = (record_ctx or {}).get("previous") or {}
        title = prev.get("title") or params.get("reminder_title_query") or params.get("reminder_id") or "Reminder"
        action.human_title = f"Reschedule reminder: {title}"
        if params.get("new_remind_at_utc") and not params.get("time_ambiguous") and not params.get("date_missing"):
            new_dt = _to_utc_dt(str(params["new_remind_at_utc"]))
            if prev.get("remind_at_utc"):
                prev_dt = _to_utc_dt(str(prev["remind_at_utc"]))
                action.human_description = (
                    f"Reschedule reminder '{title}' from {_format_local_dt(prev_dt, tz_name)} "
                    f"to {_format_local_dt(new_dt, tz_name)}."
                )
            else:
                action.human_description = f"Reschedule reminder '{title}' to {_format_local_dt(new_dt, tz_name)}."
        else:
            action.human_description = f"Reschedule reminder '{title}' (new date/time needs clarification)."
    elif atype == ActionType.REMINDER_CANCEL.value:
        prev = (record_ctx or {}).get("previous") or {}
        title = prev.get("title") or params.get("reminder_title_query") or params.get("reminder_id") or "Reminder"
        prev_status = prev.get("status")
        action.human_title = f"Cancel reminder: {title}"
        if prev_status:
            action.human_description = f"Cancel reminder '{title}' (previous status: {prev_status} -> proposed status: cancelled)."
        else:
            action.human_description = f"Cancel reminder '{title}'."
    elif atype == ActionType.TASK_CREATE.value:
        title = params.get("title", "Task")
        action.human_title = f"Create task: {title}"
        action.human_description = f"Save local task '{title}'."
    elif atype == ActionType.TASK_COMPLETE.value:
        q = params.get("task_title_query") or params.get("task_id") or "task"
        action.human_title = f"Complete task: {q}"
        action.human_description = f"Mark task '{q}' as completed."
    elif atype == ActionType.TASK_REOPEN.value:
        prev = (record_ctx or {}).get("previous") or {}
        title = prev.get("title") or params.get("task_title_query") or params.get("task_id") or "task"
        prev_status = prev.get("status")
        action.human_title = f"Reopen task: {title}"
        if prev_status:
            action.human_description = f"Reopen task '{title}' (previous status: {prev_status} -> proposed status: pending)."
        else:
            action.human_description = f"Reopen task '{title}' as pending."
    elif atype == ActionType.TASK_RENAME.value:
        prev = (record_ctx or {}).get("previous") or {}
        old_title = prev.get("title") or params.get("task_title_query") or params.get("task_id") or "task"
        new_title = params.get("new_title") or old_title
        action.human_title = f"Rename task: {old_title} -> {new_title}"
        action.human_description = f"Rename task from '{old_title}' to '{new_title}'."
    elif atype == ActionType.WHATSAPP_PREPARE.value:
        rec = params.get("recipient_name") or params.get("recipient_query") or "recipient"
        action.human_title = f"Prepare WhatsApp message for {rec}"
        action.human_description = f"Prepare WhatsApp draft for {rec}: \"{params.get('message', '')}\" (awaits your Send tap)."
    elif atype == ActionType.EMAIL_DRAFT.value:
        rec = params.get("recipient_name") or params.get("recipient_query") or "recipient"
        action.human_title = f"Prepare email draft for {rec}"
        action.human_description = f"Save local email draft to {rec} with subject '{params.get('subject', '')}'."
    elif atype == ActionType.CALENDAR_EXPORT_ICS.value:
        action.human_title = "Prepare .ics calendar export"
        action.human_description = "Generate an iCalendar (.ics) file ready to import."


def _format_24h_to_12h(hour24: int, minute: int) -> str:
    mer = "AM" if hour24 < 12 else "PM"
    h12 = hour24 % 12 or 12
    return f"{h12}:{minute:02d} {mer}"


def _build_date_time_clarification_options(params: dict[str, Any]) -> list[dict[str, str]]:
    if params.get("conflict_options"):
        return list(params["conflict_options"])
    date_hint = params.get("date_hint")
    time_hint = params.get("time_hint")
    if date_hint:
        return [
            {"value": f"{date_hint} 9:00 am", "label": f"{date_hint} at 9:00 AM"},
            {"value": f"{date_hint} 5:00 pm", "label": f"{date_hint} at 5:00 PM"},
        ]
    if isinstance(time_hint, str) and ":" in time_hint:
        hh, mm = (int(x) for x in time_hint.split(":", 1))
        t_label = _format_24h_to_12h(hh, mm)
        return [
            {"value": f"today {t_label.lower()}", "label": f"Today at {t_label}"},
            {"value": f"tomorrow {t_label.lower()}", "label": f"Tomorrow at {t_label}"},
        ]
    return [
        {"value": "today 9:00 am", "label": "Today at 9:00 AM"},
        {"value": "tomorrow 10:00 am", "label": "Tomorrow at 10:00 AM"},
        {"value": "tomorrow 5:00 pm", "label": "Tomorrow at 5:00 PM"},
    ]


def _create_clarification_if_needed(
    db: Session,
    plan: Plan,
    action: ActionRecord,
    params: dict[str, Any],
) -> None:
    atype = action.action_type
    if atype == ActionType.CALENDAR_CREATE_EVENT.value:
        if params.get("date_missing") or not params.get("start_at_utc"):
            note = params.get("ambiguity_note")
            if params.get("time_ambiguous") and params.get("hour_hint") is not None:
                h = int(params["hour_hint"])
                m = int(params.get("minute_hint") or 0)
                question = note or f"Should '{h}:{m:02d}' be in the morning (AM) or evening (PM)?"
                options = [
                    {"value": "am", "label": f"{h}:{m:02d} AM (Morning)"},
                    {"value": "pm", "label": f"{h}:{m:02d} PM (Evening)"},
                ]
                field_name = "meridiem"
            else:
                question = note or f"What date and time should '{params.get('title', 'this event')}' be scheduled for?"
                options = _build_date_time_clarification_options(params)
                field_name = "start_at_utc"

            db.add(
                ClarificationRecord(
                    plan_id=plan.id,
                    plan_version=plan.current_version,
                    action_id=action.id,
                    field_name=field_name,
                    question=question,
                    options_json=json.dumps(options),
                    allowed_format="choice_or_text",
                    status="pending",
                )
            )
        elif params.get("conflict_options"):
            question = params.get("ambiguity_note") or f"Please clarify the time for '{params.get('title', 'this event')}'."
            db.add(
                ClarificationRecord(
                    plan_id=plan.id,
                    plan_version=plan.current_version,
                    action_id=action.id,
                    field_name="start_at_utc",
                    question=question,
                    options_json=json.dumps(list(params["conflict_options"])),
                    allowed_format="choice_or_text",
                    status="pending",
                )
            )
        elif params.get("time_ambiguous"):
            dt = datetime.fromisoformat(str(params["start_at_utc"]))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            tz = get_zoneinfo(plan.timezone)
            local_dt = dt.astimezone(tz)
            h12 = local_dt.hour % 12 or 12
            question = params.get("ambiguity_note") or f"Did you mean {h12}:{local_dt.minute:02d} AM or PM?"
            options = [
                {"value": "am", "label": f"{h12}:{local_dt.minute:02d} AM (Morning)"},
                {"value": "pm", "label": f"{h12}:{local_dt.minute:02d} PM (Evening)"},
            ]
            db.add(
                ClarificationRecord(
                    plan_id=plan.id,
                    plan_version=plan.current_version,
                    action_id=action.id,
                    field_name="meridiem",
                    question=question,
                    options_json=json.dumps(options),
                    allowed_format="choice",
                    status="pending",
                )
            )

    elif atype == ActionType.REMINDER_CREATE.value:
        if params.get("source_action_ref"):
            if not params.get("remind_at_utc") and params.get("offset_minutes") is None:
                db.add(
                    ClarificationRecord(
                        plan_id=plan.id,
                        plan_version=plan.current_version,
                        action_id=action.id,
                        field_name="reminder_offset_or_time",
                        question=f"How far in advance should I set '{params.get('title', 'the reminder')}'?",
                        options_json=json.dumps([
                            {"value": "15", "label": "15 minutes before"},
                            {"value": "30", "label": "30 minutes before"},
                            {"value": "60", "label": "1 hour before"},
                        ]),
                        allowed_format="choice_or_text",
                        status="pending",
                    )
                )
        elif params.get("time_ambiguous") and params.get("hour_hint") is not None:
            h = int(params["hour_hint"])
            m = int(params.get("minute_hint") or 0)
            db.add(
                ClarificationRecord(
                    plan_id=plan.id,
                    plan_version=plan.current_version,
                    action_id=action.id,
                    field_name="meridiem",
                    question=f"Time '{h}:{m:02d}' is ambiguous (AM or PM not specified).",
                    options_json=json.dumps([
                        {"value": "am", "label": f"{h}:{m:02d} AM (Morning)"},
                        {"value": "pm", "label": f"{h}:{m:02d} PM (Evening)"},
                    ]),
                    allowed_format="choice_or_text",
                    status="pending",
                )
            )
        elif not params.get("remind_at_utc") or params.get("time_ambiguous"):
            db.add(
                ClarificationRecord(
                    plan_id=plan.id,
                    plan_version=plan.current_version,
                    action_id=action.id,
                    field_name="reminder_offset_or_time",
                    question=f"What date and time should I set '{params.get('title', 'this reminder')}' for?",
                    options_json=json.dumps(_build_date_time_clarification_options(params)),
                    allowed_format="choice_or_text",
                    status="pending",
                )
            )

    if atype in {ActionType.WHATSAPP_PREPARE.value, ActionType.EMAIL_DRAFT.value}:
        query = str(params.get("recipient_query", "")).strip()
        needs_phone = atype == ActionType.WHATSAPP_PREPARE.value and not params.get("phone_e164")
        needs_email = atype == ActionType.EMAIL_DRAFT.value and not params.get("recipient_email")
        if needs_phone or needs_email:
            res = resolve_contact_by_query(db, query)
            if res.status == "ambiguous":
                options = []
                for c in res.matches:
                    detail = c.phone_e164 if atype == ActionType.WHATSAPP_PREPARE.value else c.email
                    options.append({
                        "value": c.id,
                        "label": f"{c.name}" + (f" ({c.relationship_label})" if c.relationship_label else ""),
                        "description": detail or "No contact address stored",
                    })
                db.add(
                    ClarificationRecord(
                        plan_id=plan.id,
                        plan_version=plan.current_version,
                        action_id=action.id,
                        field_name="contact_id",
                        question=f"Multiple contacts match '{query}'. Which person should receive this message?",
                        options_json=json.dumps(options),
                        allowed_format="choice",
                        status="pending",
                    )
                )
            elif res.status == "not_found":
                channel_label = "phone number" if atype == ActionType.WHATSAPP_PREPARE.value else "email address"
                db.add(
                    ClarificationRecord(
                        plan_id=plan.id,
                        plan_version=plan.current_version,
                        action_id=action.id,
                        field_name="recipient_contact_or_address",
                        question=(
                            f"I could not find '{query}' in your saved contacts. "
                            f"Please enter their {channel_label} (with country code for phone) or add them to Contacts."
                        ),
                        options_json="[]",
                        allowed_format="text",
                        status="pending",
                    )
                )
            elif res.selected is not None:
                c = res.selected
                missing_field = "phone number" if atype == ActionType.WHATSAPP_PREPARE.value else "email address"
                db.add(
                    ClarificationRecord(
                        plan_id=plan.id,
                        plan_version=plan.current_version,
                        action_id=action.id,
                        field_name="recipient_contact_or_address",
                        question=f"Contact '{c.name}' does not have a saved {missing_field}. Please provide one.",
                        options_json="[]",
                        allowed_format="text",
                        status="pending",
                    )
                )

    uncertainty_prompt = params.get("uncertainty_prompt")
    if isinstance(uncertainty_prompt, dict) and uncertainty_prompt.get("question"):
        db.add(
            ClarificationRecord(
                plan_id=plan.id,
                plan_version=plan.current_version,
                action_id=action.id,
                field_name=str(uncertainty_prompt.get("field_name") or "intent_confirmation"),
                question=str(uncertainty_prompt["question"])[:500],
                options_json=json.dumps(uncertainty_prompt.get("options") or []),
                allowed_format=str(uncertainty_prompt.get("allowed_format") or "choice_or_text"),
                status="pending",
            )
        )

    record_clr = params.get("record_clarification")
    if isinstance(record_clr, dict) and record_clr.get("question"):
        db.add(
            ClarificationRecord(
                plan_id=plan.id,
                plan_version=plan.current_version,
                action_id=action.id,
                field_name=str(record_clr["field_name"]),
                question=str(record_clr["question"])[:500],
                options_json=json.dumps(record_clr.get("options") or []),
                allowed_format=str(record_clr.get("allowed_format") or "choice"),
                status="pending",
            )
        )

    if atype == ActionType.CALENDAR_RESCHEDULE.value:
        if params.get("date_missing") or not params.get("new_start_at_utc"):
            note = params.get("ambiguity_note")
            if params.get("time_ambiguous") and params.get("hour_hint") is not None:
                h = int(params["hour_hint"])
                m = int(params.get("minute_hint") or 0)
                question = note or f"Should '{h}:{m:02d}' be in the morning (AM) or evening (PM)?"
                options = [
                    {"value": "am", "label": f"{h}:{m:02d} AM (Morning)"},
                    {"value": "pm", "label": f"{h}:{m:02d} PM (Evening)"},
                ]
                field_name = "meridiem"
            else:
                question = note or f"What new date and time should '{params.get('event_title_query', 'this event')}' be rescheduled to?"
                options = _build_date_time_clarification_options(params)
                field_name = "start_at_utc"
            db.add(
                ClarificationRecord(
                    plan_id=plan.id,
                    plan_version=plan.current_version,
                    action_id=action.id,
                    field_name=field_name,
                    question=question,
                    options_json=json.dumps(options),
                    allowed_format="choice_or_text",
                    status="pending",
                )
            )
    elif atype == ActionType.REMINDER_RESCHEDULE.value:
        if params.get("date_missing") or not params.get("new_remind_at_utc"):
            if params.get("time_ambiguous") and params.get("hour_hint") is not None:
                h = int(params["hour_hint"])
                m = int(params.get("minute_hint") or 0)
                db.add(
                    ClarificationRecord(
                        plan_id=plan.id,
                        plan_version=plan.current_version,
                        action_id=action.id,
                        field_name="meridiem",
                        question=f"Time '{h}:{m:02d}' is ambiguous (AM or PM not specified).",
                        options_json=json.dumps([
                            {"value": "am", "label": f"{h}:{m:02d} AM (Morning)"},
                            {"value": "pm", "label": f"{h}:{m:02d} PM (Evening)"},
                        ]),
                        allowed_format="choice_or_text",
                        status="pending",
                    )
                )
            else:
                db.add(
                    ClarificationRecord(
                        plan_id=plan.id,
                        plan_version=plan.current_version,
                        action_id=action.id,
                        field_name="reminder_offset_or_time",
                        question=f"What new date and time should I reschedule '{params.get('reminder_title_query', 'this reminder')}' to?",
                        options_json=json.dumps(_build_date_time_clarification_options(params)),
                        allowed_format="choice_or_text",
                        status="pending",
                    )
                )


def _resolve_contact_fields_for_spec(db: Session, action_type: str, params: dict[str, Any]) -> dict[str, Any]:
    if action_type not in {ActionType.WHATSAPP_PREPARE.value, ActionType.EMAIL_DRAFT.value}:
        return params
    if params.get("contact_id"):
        c = db.get(Contact, params["contact_id"])
        if c:
            params["recipient_name"] = c.name
            if action_type == ActionType.WHATSAPP_PREPARE.value and c.phone_e164:
                params["phone_e164"] = c.phone_e164
            if action_type == ActionType.EMAIL_DRAFT.value and c.email:
                params["recipient_email"] = c.email
        return params

    query = str(params.get("recipient_query", "")).strip()
    res = resolve_contact_by_query(db, query)
    if res.status == "resolved" and res.selected is not None:
        c = res.selected
        params["contact_id"] = c.id
        params["recipient_name"] = c.name
        if action_type == ActionType.WHATSAPP_PREPARE.value and c.phone_e164:
            params["phone_e164"] = c.phone_e164
        if action_type == ActionType.EMAIL_DRAFT.value and c.email:
            params["recipient_email"] = c.email
    return params


def _to_utc_dt(value: datetime | str) -> datetime:
    dt = datetime.fromisoformat(value) if isinstance(value, str) else value
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def resolve_effective_timezone(
    explicit_tz: str | None = None,
    correction_tz: str | None = None,
    prefs: Any | None = None,
    safe_default: str | None = None,
) -> tuple[str, str]:
    """Resolve timezone following preference precedence: explicit -> correction -> user pref -> safe default."""
    if explicit_tz:
        return explicit_tz, "explicit_instruction"
    if correction_tz:
        return correction_tz, "contextual_correction"
    pref_tz = getattr(prefs, "timezone", None) if prefs is not None else None
    if pref_tz:
        return str(pref_tz), "user_preference"
    fallback = safe_default or get_settings().default_timezone
    return fallback, "safe_default"


def resolve_effective_duration_minutes(
    explicit_duration: int | None = None,
    correction_duration: int | None = None,
    prefs: Any | None = None,
    safe_default: int = 60,
) -> tuple[int, str]:
    """Resolve event duration following precedence: explicit -> correction -> user pref -> safe default (60)."""
    if explicit_duration is not None and 5 <= int(explicit_duration) <= 1440:
        return int(explicit_duration), "explicit_instruction"
    if correction_duration is not None and 5 <= int(correction_duration) <= 1440:
        return int(correction_duration), "contextual_correction"
    pref_dur = getattr(prefs, "default_event_duration_minutes", None) if prefs is not None else None
    if pref_dur is not None and 5 <= int(pref_dur) <= 1440:
        return int(pref_dur), "user_preference"
    return int(safe_default), "safe_default"


def resolve_effective_reminder_offset(
    explicit_offset: int | None = None,
    correction_offset: int | None = None,
    prefs: Any | None = None,
    safe_default: int | None = 60,
) -> tuple[int | None, str]:
    """Resolve reminder offset following precedence: explicit -> correction -> user pref -> safe default -> clarification."""
    if explicit_offset is not None and 0 <= int(explicit_offset) <= 10080:
        return int(explicit_offset), "explicit_instruction"
    if correction_offset is not None and 0 <= int(correction_offset) <= 10080:
        return int(correction_offset), "contextual_correction"
    pref_off = getattr(prefs, "default_reminder_offset_minutes", None) if prefs is not None else None
    if pref_off is not None and 0 <= int(pref_off) <= 10080:
        return int(pref_off), "user_preference"
    if safe_default is not None and 0 <= int(safe_default) <= 10080:
        return int(safe_default), "safe_default"
    return None, "clarification"


def get_effective_preferences(db: Session) -> dict[str, Any]:
    """Read InstallationPreference safely across Stage A/B schemas."""
    settings = get_settings()
    prefs = db.scalars(select(InstallationPreference).limit(1)).first()
    tz_val, _ = resolve_effective_timezone(prefs=prefs, safe_default=settings.default_timezone)
    dur_val, _ = resolve_effective_duration_minutes(prefs=prefs, safe_default=settings.default_event_duration_minutes)
    rem_val, _ = resolve_effective_reminder_offset(prefs=prefs, safe_default=None)
    return {
        "timezone": tz_val,
        "default_event_duration_minutes": dur_val,
        "default_reminder_offset_minutes": rem_val,
        "raw_prefs": prefs,
    }


_RECORD_EDIT_ACTION_TYPES = frozenset({
    ActionType.TASK_REOPEN.value,
    ActionType.TASK_RENAME.value,
    ActionType.CALENDAR_RESCHEDULE.value,
    ActionType.REMINDER_RESCHEDULE.value,
    ActionType.REMINDER_CANCEL.value,
})


def resolve_record_edit_target(
    db: Session,
    action_type: str,
    params: dict[str, Any],
    tz_name: str,
) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any] | None]:
    """Look up target TaskItem/CalendarEvent/ReminderItem, disambiguate if multiple match, and capture prev vs proposed."""
    if action_type not in _RECORD_EDIT_ACTION_TYPES:
        return params, None, None

    if action_type in {ActionType.TASK_REOPEN.value, ActionType.TASK_RENAME.value}:
        task_id = params.get("task_id")
        query = str(params.get("task_title_query") or "").strip()
        task: TaskItem | None = db.get(TaskItem, task_id) if task_id else None
        if task is not None and task.status != "cancelled":
            params["task_title_query"] = params.get("task_title_query") or task.title
            ctx = {
                "target_type": "task",
                "target_id": task.id,
                "previous": {"title": task.title, "status": task.status},
                "proposed": {
                    "title": params.get("new_title") or task.title,
                    "status": "pending" if action_type == ActionType.TASK_REOPEN.value else task.status,
                },
            }
            return params, ctx, None

        if query:
            candidates = list(
                db.scalars(
                    select(TaskItem)
                    .where(TaskItem.status != "cancelled")
                    .order_by(TaskItem.created_at.desc())
                ).all()
            )
            ql = query.lower()
            if action_type == ActionType.TASK_REOPEN.value:
                comp = [
                    t
                    for t in candidates
                    if t.status == "completed"
                    and (ql in t.title.lower() or ql in {"task", "last task", "my task"})
                ]
                matches = comp if comp else [t for t in candidates if ql in t.title.lower()]
            else:
                matches = [t for t in candidates if ql in t.title.lower()]

            if len(matches) == 1:
                t = matches[0]
                params["task_id"] = t.id
                params["task_title_query"] = t.title
                ctx = {
                    "target_type": "task",
                    "target_id": t.id,
                    "previous": {"title": t.title, "status": t.status},
                    "proposed": {
                        "title": params.get("new_title") or t.title,
                        "status": "pending" if action_type == ActionType.TASK_REOPEN.value else t.status,
                    },
                }
                return params, ctx, None
            if len(matches) > 1:
                verb = "reopen" if action_type == ActionType.TASK_REOPEN.value else "rename"
                clr = {
                    "field_name": "task_id",
                    "question": f"Multiple tasks match '{query}'. Which task should I {verb}?",
                    "options": [
                        {
                            "value": t.id,
                            "label": f"{t.title} ({t.status})",
                            "description": t.description or f"Status: {t.status}",
                        }
                        for t in matches[:8]
                    ],
                    "allowed_format": "choice",
                }
                return params, None, clr
        return params, None, None

    if action_type == ActionType.CALENDAR_RESCHEDULE.value:
        def _cal_ctx(ev: CalendarEvent) -> dict[str, Any]:
            ev_s = _to_utc_dt(ev.start_at_utc)
            ev_e = _to_utc_dt(ev.end_at_utc)
            dur_mins = params.get("duration_minutes") or max(
                5, min(1440, int((ev_e - ev_s).total_seconds() // 60) or 60)
            )
            params["duration_minutes"] = int(dur_mins)
            if params.get("new_start_at_utc") and not params.get("new_end_at_utc"):
                ns = _to_utc_dt(str(params["new_start_at_utc"]))
                params["new_end_at_utc"] = (ns + timedelta(minutes=int(dur_mins))).isoformat()
            return {
                "target_type": "calendar_event",
                "target_id": ev.id,
                "previous": {
                    "title": ev.title,
                    "start_at_utc": ev_s.isoformat(),
                    "end_at_utc": ev_e.isoformat(),
                    "status": ev.status,
                },
                "proposed": {
                    "title": ev.title,
                    "start_at_utc": params.get("new_start_at_utc"),
                    "end_at_utc": params.get("new_end_at_utc"),
                    "duration_minutes": int(dur_mins),
                },
            }

        event_id = params.get("event_id")
        query = str(params.get("event_title_query") or "").strip()
        ev: CalendarEvent | None = db.get(CalendarEvent, event_id) if event_id else None
        if ev is not None and ev.status != "cancelled":
            params["event_title_query"] = params.get("event_title_query") or ev.title
            return params, _cal_ctx(ev), None

        if query:
            candidates = list(
                db.scalars(
                    select(CalendarEvent)
                    .where(CalendarEvent.status != "cancelled")
                    .order_by(CalendarEvent.start_at_utc)
                ).all()
            )
            ql = query.lower()
            matches = (
                candidates
                if ql in {"appointment", "meeting", "event", "calendar event"}
                else [e for e in candidates if ql in e.title.lower()]
            )
            if len(matches) == 1:
                ev = matches[0]
                params["event_id"] = ev.id
                params["event_title_query"] = ev.title
                return params, _cal_ctx(ev), None
            if len(matches) > 1:
                clr = {
                    "field_name": "event_id",
                    "question": f"Multiple calendar events match '{query}'. Which event should I reschedule?",
                    "options": [
                        {
                            "value": e.id,
                            "label": f"{e.title} ({_format_local_dt(e.start_at_utc, tz_name)})",
                            "description": e.location or "Local calendar event",
                        }
                        for e in matches[:8]
                    ],
                    "allowed_format": "choice",
                }
                return params, None, clr
        return params, None, None

    # reminder_reschedule & reminder_cancel
    def _rem_ctx(rem: ReminderItem) -> dict[str, Any]:
        rem_at = _to_utc_dt(rem.remind_at_utc)
        return {
            "target_type": "reminder",
            "target_id": rem.id,
            "previous": {
                "title": rem.title,
                "remind_at_utc": rem_at.isoformat(),
                "status": rem.status,
            },
            "proposed": {
                "title": rem.title,
                "remind_at_utc": params.get("new_remind_at_utc"),
                "status": "cancelled" if action_type == ActionType.REMINDER_CANCEL.value else "scheduled",
            },
        }

    reminder_id = params.get("reminder_id")
    query = str(params.get("reminder_title_query") or "").strip()
    rem: ReminderItem | None = db.get(ReminderItem, reminder_id) if reminder_id else None
    if rem is not None and rem.status != "cancelled":
        params["reminder_title_query"] = params.get("reminder_title_query") or rem.title
        return params, _rem_ctx(rem), None

    if query:
        candidates = list(
            db.scalars(
                select(ReminderItem)
                .where(ReminderItem.status != "cancelled")
                .order_by(ReminderItem.remind_at_utc)
            ).all()
        )
        ql = query.lower()
        sched = [
            r
            for r in candidates
            if r.status == "scheduled"
            and (ql in r.title.lower() or ql in {"reminder", "my reminder"})
        ]
        matches = sched if sched else [r for r in candidates if ql in r.title.lower()]
        if len(matches) == 1:
            rem = matches[0]
            params["reminder_id"] = rem.id
            params["reminder_title_query"] = rem.title
            return params, _rem_ctx(rem), None
        if len(matches) > 1:
            verb = "cancel" if action_type == ActionType.REMINDER_CANCEL.value else "reschedule"
            clr = {
                "field_name": "reminder_id",
                "question": f"Multiple reminders match '{query}'. Which reminder should I {verb}?",
                "options": [
                    {
                        "value": r.id,
                        "label": f"{r.title} ({_format_local_dt(r.remind_at_utc, tz_name)})",
                        "description": f"Status: {r.status}",
                    }
                    for r in matches[:8]
                ],
                "allowed_format": "choice",
            }
            return params, None, clr

    return params, None, None


def check_plan_calendar_conflicts(
    db: Session,
    actions: Sequence[ActionRecord | ProposedActionSpec | dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Detect interval overlaps between proposed calendar actions and existing active CalendarEvents.

    Uses strict interval overlap (`existing_start < proposed_end and existing_end > proposed_start`),
    ignores events with `status == "cancelled"` when present, and attaches `conflict_warning`
    metadata without silently rescheduling any existing or proposed event.
    """
    existing_events = [
        ev
        for ev in db.scalars(select(CalendarEvent)).all()
        if getattr(ev, "status", "confirmed") != "cancelled"
    ]
    if not existing_events or not actions:
        return {}

    conflicts: dict[str, dict[str, Any]] = {}
    for idx, item in enumerate(actions):
        if isinstance(item, ActionRecord):
            key = item.id
            atype = item.action_type
            status = item.status
            params = json.loads(item.params_json or "{}")
        elif isinstance(item, ProposedActionSpec):
            key = item.ref_id
            atype = item.action_type
            status = "draft"
            params = dict(item.params)
        else:
            key = str(item.get("id") or item.get("ref_id") or f"idx_{idx}")
            atype = str(item.get("action_type") or "")
            status = str(item.get("status") or "draft")
            params = dict(item.get("params") or item)

        if status == ActionStatus.CANCELLED.value:
            continue
        if atype not in {ActionType.CALENDAR_CREATE_EVENT.value, "calendar_reschedule"}:
            continue

        start_raw = params.get("start_at_utc") or params.get("new_start_at_utc")
        if not start_raw:
            continue
        prop_start = _to_utc_dt(start_raw)
        end_raw = params.get("end_at_utc") or params.get("new_end_at_utc")
        if end_raw:
            prop_end = _to_utc_dt(end_raw)
        else:
            dur = int(params.get("duration_minutes") or 60)
            prop_end = prop_start + timedelta(minutes=dur)

        exclude_event_id = params.get("event_id")
        tz_name = str(params.get("timezone") or "Asia/Kolkata")
        matched_events: list[dict[str, str]] = []
        for ev in existing_events:
            if exclude_event_id and ev.id == exclude_event_id:
                continue
            ev_start = _to_utc_dt(ev.start_at_utc)
            ev_end = _to_utc_dt(ev.end_at_utc)
            if ev_start < prop_end and ev_end > prop_start:
                matched_events.append(
                    {
                        "event_id": ev.id,
                        "title": ev.title,
                        "start_at_utc": ev_start.isoformat(),
                        "end_at_utc": ev_end.isoformat(),
                    }
                )

        if matched_events:
            first_ev = matched_events[0]
            first_s = _format_local_time_only(_to_utc_dt(first_ev["start_at_utc"]), tz_name)
            first_e = _format_local_time_only(_to_utc_dt(first_ev["end_at_utc"]), tz_name)
            extra = f" (+{len(matched_events) - 1} more)" if len(matched_events) > 1 else ""
            warning = (
                f"Overlaps with existing calendar event '{first_ev['title']}' "
                f"({first_s} - {first_e}){extra}. Existing events will not be rescheduled automatically."
            )
            info = {
                "has_conflict": True,
                "conflict_warning": warning,
                "conflicting_events": matched_events,
            }
            conflicts[key] = info
            if isinstance(item, ActionRecord):
                setattr(item, "_conflict_warning", info)
            elif isinstance(item, ProposedActionSpec):
                item.params["conflict_warning"] = warning
                item.params["conflicting_events"] = matched_events
            elif isinstance(item, dict):
                if "params" in item and isinstance(item["params"], dict):
                    item["params"]["conflict_warning"] = warning
                    item["params"]["conflicting_events"] = matched_events
                else:
                    item["conflict_warning"] = warning
                    item["conflicting_events"] = matched_events

    return conflicts


def create_plan_from_intelligence(
    db: Session,
    session: ConversationSession,
    source_text: str,
    tz_name: str,
    intel: IntelligenceOutput,
) -> Plan:
    """Create a validated, dependency-ordered Plan from structured IntelligenceOutput."""
    settings = get_settings()
    prefs = db.scalars(select(InstallationPreference).limit(1)).first()
    effective_tz, _ = resolve_effective_timezone(
        explicit_tz=tz_name or None,
        prefs=prefs,
        safe_default=settings.default_timezone,
    )
    tz_name = effective_tz
    if intel.kind == "unsupported":
        raise PolicyRejectionError(
            intel.unsupported_reason
            or "This request falls outside AutoCore's supported safe actions."
        )
    if not intel.actions:
        raise ValidationDomainError(
            "No supported actions could be constructed from your instruction. Please rephrase with a calendar event, task, reminder, WhatsApp draft, or email draft."
        )
    if len(intel.actions) > settings.max_actions_per_plan:
        raise ValidationDomainError(f"Plan exceeds maximum limit of {settings.max_actions_per_plan} actions.")

    registry = get_connector_registry()
    ref_ids = [a.ref_id for a in intel.actions]
    if len(set(ref_ids)) != len(ref_ids):
        raise ValidationDomainError("Duplicate action ref_ids in proposed plan.")
    edges = {a.ref_id: list(a.depends_on_refs) for a in intel.actions}
    sorted_refs = validate_and_sort_dag(ref_ids, edges)
    spec_by_ref = {a.ref_id: a for a in intel.actions}

    plan = Plan(
        session_id=session.id,
        current_version=1,
        status="draft",
        source_transcript=source_text,
        interpretation_mode=intel.interpretation_mode,
        summary=intel.summary,
        timezone=tz_name,
    )
    db.add(plan)
    db.flush()

    rev1 = PlanRevision(
        plan_id=plan.id,
        version=1,
        source_text=source_text,
        interpretation_mode=intel.interpretation_mode,
        change_summary="Initial plan created",
    )
    db.add(rev1)

    ref_to_action_id: dict[str, str] = {}
    ref_to_params: dict[str, dict[str, Any]] = {}

    for idx, ref_id in enumerate(sorted_refs):
        spec: ProposedActionSpec = spec_by_ref[ref_id]
        connector = registry.get_for_action_type(spec.action_type)
        if connector is None:
            raise PolicyRejectionError(f"Unsupported action type: {spec.action_type}")

        params = dict(spec.params)
        params = _resolve_contact_fields_for_spec(db, spec.action_type, params)

        # Strip non-schema temporary hints before Pydantic validation
        hour_hint = params.pop("hour_hint", None)
        minute_hint = params.pop("minute_hint", None)
        date_hint = params.pop("date_hint", None)
        time_hint = params.pop("time_hint", None)
        conflict_options = params.pop("conflict_options", None)
        uncertainty_prompt = params.pop("uncertainty_prompt", None)
        duration_explicit = params.pop("duration_explicit", None)
        resched_date_missing = params.pop("date_missing", None) if spec.action_type in {
            ActionType.CALENDAR_RESCHEDULE.value,
            ActionType.REMINDER_RESCHEDULE.value,
        } else None
        resched_time_ambiguous = params.pop("time_ambiguous", None) if spec.action_type in {
            ActionType.CALENDAR_RESCHEDULE.value,
            ActionType.REMINDER_RESCHEDULE.value,
        } else None
        resched_ambiguity_note = params.pop("ambiguity_note", None) if spec.action_type in {
            ActionType.CALENDAR_RESCHEDULE.value,
            ActionType.REMINDER_RESCHEDULE.value,
        } else None
        params.pop("conflict_warning", None)
        params.pop("conflicting_events", None)

        params, record_ctx, record_clr = resolve_record_edit_target(db, spec.action_type, params, tz_name)

        # Apply preference precedence without ever overriding explicit user numbers
        if spec.action_type == ActionType.CALENDAR_CREATE_EVENT.value:
            explicit_dur = int(params["duration_minutes"]) if (duration_explicit is True and params.get("duration_minutes")) else (
                int(params["duration_minutes"]) if (duration_explicit is None and params.get("duration_minutes") not in (None, 60)) else None
            )
            eff_dur, _dur_src = resolve_effective_duration_minutes(
                explicit_duration=explicit_dur,
                prefs=prefs,
                safe_default=settings.default_event_duration_minutes,
            )
            params["duration_minutes"] = eff_dur
            if params.get("start_at_utc"):
                cal_start = _to_utc_dt(str(params["start_at_utc"]))
                params["end_at_utc"] = (cal_start + timedelta(minutes=eff_dur)).isoformat()

        # Resolve data dependencies from upstream actions (e.g., reminder offset or message time)
        if spec.action_type == ActionType.REMINDER_CREATE.value:
            src_ref = params.get("source_action_ref")
            if params.get("offset_minutes") is None and src_ref:
                pref_rem_off = getattr(prefs, "default_reminder_offset_minutes", None) if prefs is not None else None
                if pref_rem_off is not None:
                    eff_off, _off_src = resolve_effective_reminder_offset(
                        explicit_offset=None,
                        prefs=prefs,
                        safe_default=None,
                    )
                    if eff_off is not None:
                        params["offset_minutes"] = eff_off
            if src_ref and src_ref in ref_to_params:
                upstream = ref_to_params[src_ref]
                if upstream.get("start_at_utc") and params.get("offset_minutes") is not None:
                    up_start = datetime.fromisoformat(str(upstream["start_at_utc"]))
                    rem_dt = up_start - timedelta(minutes=int(params["offset_minutes"]))
                    params["remind_at_utc"] = rem_dt.isoformat()
                    params["time_ambiguous"] = bool(upstream.get("time_ambiguous", False))
                elif not upstream.get("start_at_utc") and upstream.get("conflict_options"):
                    # Upstream event is waiting on a schedule/DST conflict clarification
                    params.pop("remind_at_utc", None)

        if spec.action_type in {ActionType.WHATSAPP_PREPARE.value, ActionType.EMAIL_DRAFT.value}:
            src_ref = params.get("source_action_ref")
            if src_ref and src_ref in ref_to_params:
                upstream = ref_to_params[src_ref]
                if upstream.get("start_at_utc"):
                    up_dt = datetime.fromisoformat(str(upstream["start_at_utc"]))
                    formatted_dt = _format_local_dt(up_dt, tz_name)
                    tmpl = params.get("message_template") or params.get("body_template")
                    if tmpl:
                        rendered = tmpl.replace("{datetime}", formatted_dt).replace(
                            "{time}", _format_local_time_only(up_dt, tz_name)
                        )
                        if spec.action_type == ActionType.WHATSAPP_PREPARE.value:
                            params["message"] = rendered
                        else:
                            params["body"] = rendered

        validated = validate_action_params(spec.action_type, params)
        dumped_params = validated.model_dump(mode="json")
        dumped_params.pop("action_type", None)

        dep_action_ids = [ref_to_action_id[r] for r in spec.depends_on_refs if r in ref_to_action_id]
        data_dep_ids = [ref_to_action_id[r] for r in spec.data_dependency_refs if r in ref_to_action_id]
        # Store resolved upstream action_id inside source_action_ref for downstream propagation on revisions
        if dumped_params.get("source_action_ref") and dumped_params["source_action_ref"] in ref_to_action_id:
            dumped_params["source_action_ref"] = ref_to_action_id[dumped_params["source_action_ref"]]

        act_id = new_id("act")
        ref_to_action_id[ref_id] = act_id
        ref_to_params[ref_id] = dumped_params

        action = ActionRecord(
            id=act_id,
            plan_id=plan.id,
            plan_version=1,
            action_type=spec.action_type,
            execution_order=idx,
            params_json=json.dumps(dumped_params, sort_keys=True),
            params_hash=compute_params_hash(spec.action_type, dumped_params),
            depends_on_json=json.dumps(dep_action_ids),
            data_dependencies_json=json.dumps(data_dep_ids),
            required_capability=connector.required_capability,
            required_permission=connector.required_permission,
            requires_confirmation=connector.requires_confirmation,
            risk_level=connector.risk_level,
            status=ActionStatus.DRAFT.value,
            idempotency_key=f"{plan.id}:{act_id}:v1",
            human_title=spec.human_title,
            human_description=spec.human_description,
        )
        _refresh_action_descriptions(action, dumped_params, tz_name, record_ctx=record_ctx)
        db.add(action)
        db.flush()

        clar_params = dict(dumped_params)
        if hour_hint is not None:
            clar_params["hour_hint"] = hour_hint
            clar_params["minute_hint"] = minute_hint or 0
        if date_hint is not None:
            clar_params["date_hint"] = date_hint
        if time_hint is not None:
            clar_params["time_hint"] = time_hint
        if conflict_options is not None:
            clar_params["conflict_options"] = conflict_options
        if uncertainty_prompt is not None:
            clar_params["uncertainty_prompt"] = uncertainty_prompt
        if resched_date_missing is not None:
            clar_params["date_missing"] = resched_date_missing
        if resched_time_ambiguous is not None:
            clar_params["time_ambiguous"] = resched_time_ambiguous
        if resched_ambiguity_note is not None:
            clar_params["ambiguity_note"] = resched_ambiguity_note
        if record_clr is not None:
            clar_params["record_clarification"] = record_clr
        _create_clarification_if_needed(db, plan, action, clar_params)

    session.active_plan_id = plan.id
    recompute_plan_states(db, plan)
    check_plan_calendar_conflicts(db, plan.actions)
    rev1.change_summary = _format_revision_summary("Initial plan created", plan)
    db.flush()
    return plan


def recompute_plan_states(db: Session, plan: Plan) -> None:
    """Re-evaluate every action through policy and update overall Plan.status."""
    db.flush()
    actions_by_id = {a.id: a for a in plan.actions}
    for action in sorted(plan.actions, key=lambda x: x.execution_order):
        ev = evaluate_action_policy(db, action, actions_by_id)
        action.status = ev.status.value
        if ev.blocked_reason and action.status in {ActionStatus.BLOCKED.value, ActionStatus.FAILED.value}:
            action.error_message = ev.blocked_reason

    statuses = {a.status for a in plan.actions}
    if not plan.actions or statuses == {ActionStatus.CANCELLED.value}:
        plan.status = "cancelled"
    elif ActionStatus.NEEDS_CLARIFICATION.value in statuses:
        plan.status = "needs_clarification"
    elif ActionStatus.AWAITING_APPROVAL.value in statuses:
        plan.status = "awaiting_approval"
    elif ActionStatus.EXECUTING.value in statuses:
        plan.status = "executing"
    elif statuses & {ActionStatus.READY.value, ActionStatus.APPROVED.value}:
        plan.status = "ready"
    elif statuses <= {ActionStatus.COMPLETED.value, ActionStatus.CANCELLED.value}:
        plan.status = "completed"
    elif ActionStatus.AWAITING_USER_ACTION.value in statuses and not (
        statuses
        & {
            ActionStatus.READY.value,
            ActionStatus.FAILED.value,
            ActionStatus.BLOCKED.value,
            ActionStatus.UNKNOWN_OUTCOME.value,
        }
    ):
        plan.status = "awaiting_user_action"
    elif statuses & {ActionStatus.FAILED.value, ActionStatus.BLOCKED.value, ActionStatus.UNKNOWN_OUTCOME.value}:
        if statuses & {ActionStatus.COMPLETED.value, ActionStatus.AWAITING_USER_ACTION.value}:
            plan.status = "partially_completed"
        else:
            plan.status = "failed"
    else:
        plan.status = "awaiting_approval"
    db.flush()


def _propagate_downstream_dependencies(
    db: Session,
    plan: Plan,
    updated_action: ActionRecord,
) -> list[str]:
    """Propagate parameter updates to unexecuted downstream dependent actions and invalidate stale approvals."""
    updated_params = json.loads(updated_action.params_json)
    affected_ids: list[str] = []
    tz_name = plan.timezone

    if updated_action.action_type != ActionType.CALENDAR_CREATE_EVENT.value:
        return affected_ids

    start_raw = updated_params.get("start_at_utc")
    if not start_raw:
        return affected_ids
    new_start = datetime.fromisoformat(str(start_raw))

    for act in plan.actions:
        if act.id == updated_action.id:
            continue
        if act.status in {
            ActionStatus.COMPLETED.value,
            ActionStatus.AWAITING_USER_ACTION.value,
            ActionStatus.CANCELLED.value,
            ActionStatus.EXECUTING.value,
        }:
            continue

        dep_ids = set(json.loads(act.depends_on_json or "[]")) | set(json.loads(act.data_dependencies_json or "[]"))
        p = json.loads(act.params_json)
        if updated_action.id not in dep_ids and p.get("source_action_ref") != updated_action.id:
            continue

        changed = False
        if act.action_type == ActionType.REMINDER_CREATE.value and p.get("offset_minutes") is not None:
            new_rem = new_start - timedelta(minutes=int(p["offset_minutes"]))
            p["remind_at_utc"] = new_rem.isoformat()
            p["time_ambiguous"] = bool(updated_params.get("time_ambiguous", False))
            changed = True
        elif act.action_type in {ActionType.WHATSAPP_PREPARE.value, ActionType.EMAIL_DRAFT.value}:
            formatted_dt = _format_local_dt(new_start, tz_name)
            formatted_t = _format_local_time_only(new_start, tz_name)
            tmpl = p.get("message_template") or p.get("body_template")
            if tmpl:
                rendered = tmpl.replace("{datetime}", formatted_dt).replace("{time}", formatted_t)
                if act.action_type == ActionType.WHATSAPP_PREPARE.value:
                    p["message"] = rendered
                else:
                    p["body"] = rendered
                changed = True
            else:
                # Replace time mention if template wasn't preserved
                field = "message" if act.action_type == ActionType.WHATSAPP_PREPARE.value else "body"
                if field in p and p[field]:
                    updated_text = str(p[field])
                    if "{datetime}" in updated_text or "{time}" in updated_text:
                        updated_text = updated_text.replace("{datetime}", formatted_dt).replace("{time}", formatted_t)
                    else:
                        replaced = re.sub(
                            r"\d{1,2}\s+[A-Za-z]{3}\s+\d{4}\s+at\s+\d{1,2}:\d{2}\s+[AP]M\s+[A-Za-z0-9_+-]+",
                            formatted_dt,
                            updated_text,
                        )
                        if replaced == updated_text:
                            replaced = re.sub(
                                r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm|o'clock|baje)\b",
                                formatted_t,
                                updated_text,
                                flags=re.IGNORECASE,
                            )
                        updated_text = replaced
                    p[field] = updated_text
                    changed = True

        if changed:
            validated = validate_action_params(act.action_type, p)
            dumped = validated.model_dump(mode="json")
            dumped.pop("action_type", None)
            act.params_json = json.dumps(dumped, sort_keys=True)
            act.params_hash = compute_params_hash(act.action_type, dumped)
            _refresh_action_descriptions(act, dumped, tz_name)
            invalidate_action_approvals(db, act.id, "Propagated change from upstream action")
            affected_ids.append(act.id)

    return affected_ids


def apply_corrections_to_plan(
    db: Session,
    plan: Plan,
    source_text: str,
    intel: IntelligenceOutput,
    reference_now_utc: datetime,
) -> tuple[Plan, list[str]]:
    """Apply contextual corrections atomically, bump plan version, propagate dependencies, and invalidate stale approvals."""
    if plan.status in {
        PlanStatus.COMPLETED.value,
        PlanStatus.CANCELLED.value,
        PlanStatus.EXECUTING.value,
    }:
        raise ValidationDomainError(
            "This plan has already completed, been cancelled, or is currently executing and cannot be modified. Please start a new request."
        )

    editable_statuses = {
        ActionStatus.DRAFT.value,
        ActionStatus.NEEDS_CLARIFICATION.value,
        ActionStatus.AWAITING_APPROVAL.value,
        ActionStatus.APPROVED.value,
        ActionStatus.READY.value,
        ActionStatus.BLOCKED.value,
    }
    editable_actions = [a for a in plan.actions if a.status in editable_statuses]

    # Cancel entire pending plan if requested
    if any(c.operation == "cancel_plan" for c in intel.corrections):
        if not editable_actions:
            raise ValidationDomainError("No pending unexecuted actions remain to cancel. Completed actions cannot be reversed automatically.")
        plan.current_version += 1
        for a in editable_actions:
            a.status = ActionStatus.CANCELLED.value
            a.plan_version = plan.current_version
            invalidate_action_approvals(db, a.id, "Plan cancelled by user")
        for clr in plan.clarifications:
            if clr.status == "pending":
                clr.status = "cancelled"
        db.add(
            PlanRevision(
                plan_id=plan.id,
                version=plan.current_version,
                source_text=source_text,
                interpretation_mode=intel.interpretation_mode,
                change_summary=_format_revision_summary("Pending actions cancelled by user", plan),
            )
        )
        recompute_plan_states(db, plan)
        return plan, ["Cancelled all pending actions."]

    if not editable_actions and intel.corrections:
        raise ValidationDomainError(
            "These actions have already executed and cannot be silently modified. Please start a new request."
        )

    # Ensure prior revision has a snapshot for revert_last if plan was seeded without one
    if plan.revisions:
        last_rev = max(plan.revisions, key=lambda r: r.version)
        if _extract_revision_snapshot(last_rev.change_summary) is None:
            last_rev.change_summary = _format_revision_summary(last_rev.change_summary, plan)

    plan.current_version += 1
    changes: list[str] = []

    for corr in intel.corrections:
        _apply_single_correction(db, plan, editable_actions, corr, reference_now_utc, changes)

    # Bump version on all editable actions, invalidate stale approvals, and update idempotency key
    for a in plan.actions:
        if a.status in editable_statuses:
            a.plan_version = plan.current_version
            a.idempotency_key = f"{plan.id}:{a.id}:v{plan.current_version}"
            invalidate_action_approvals(db, a.id, "Plan version incremented by correction")

    recompute_plan_states(db, plan)
    db.add(
        PlanRevision(
            plan_id=plan.id,
            version=plan.current_version,
            source_text=source_text,
            interpretation_mode=intel.interpretation_mode,
            change_summary=_format_revision_summary("; ".join(changes) or "Plan updated", plan),
        )
    )
    db.flush()
    return plan, changes


def _find_target_actions(editable_actions: list[ActionRecord], target_hint: str, op: str) -> list[ActionRecord]:
    hint = target_hint.lower()
    if hint in {"calendar", "event", "appointment", "meeting"}:
        return [a for a in editable_actions if a.action_type == ActionType.CALENDAR_CREATE_EVENT.value]
    if hint in {"ics", "export", "calendar_export_ics"}:
        return [a for a in editable_actions if a.action_type == ActionType.CALENDAR_EXPORT_ICS.value]
    if hint in {"reminder"}:
        return [a for a in editable_actions if a.action_type == ActionType.REMINDER_CREATE.value]
    if hint in {"whatsapp"}:
        return [a for a in editable_actions if a.action_type == ActionType.WHATSAPP_PREPARE.value]
    if hint in {"email", "mail"}:
        return [a for a in editable_actions if a.action_type == ActionType.EMAIL_DRAFT.value]
    if hint in {"task"}:
        return [a for a in editable_actions if a.action_type in {ActionType.TASK_CREATE.value, ActionType.TASK_COMPLETE.value}]

    # Auto-infer based on operation
    if op in {"update_time", "update_date", "revert_last"}:
        cal = [a for a in editable_actions if a.action_type == ActionType.CALENDAR_CREATE_EVENT.value]
        if cal:
            return cal
        return [a for a in editable_actions if a.action_type == ActionType.REMINDER_CREATE.value]
    if op == "update_offset":
        return [a for a in editable_actions if a.action_type == ActionType.REMINDER_CREATE.value]
    if op == "replace_recipient":
        return [a for a in editable_actions if a.action_type in {ActionType.WHATSAPP_PREPARE.value, ActionType.EMAIL_DRAFT.value}]
    return editable_actions


def _apply_single_correction(
    db: Session,
    plan: Plan,
    editable_actions: list[ActionRecord],
    corr: ProposedCorrection,
    reference_now_utc: datetime,
    changes: list[str],
) -> None:
    tz = get_zoneinfo(plan.timezone)
    targets = _find_target_actions(editable_actions, corr.target_hint, corr.operation)

    if corr.operation == "add_action":
        if corr.new_action is None:
            raise ValidationDomainError("No action specification provided to add to the plan.")
        settings = get_settings()
        active_non_cancelled = [a for a in plan.actions if a.status != ActionStatus.CANCELLED.value]
        if len(active_non_cancelled) >= settings.max_actions_per_plan:
            raise ValidationDomainError(
                f"Plan exceeds maximum limit of {settings.max_actions_per_plan} actions."
            )

        spec = corr.new_action
        registry = get_connector_registry()
        connector = registry.get_for_action_type(spec.action_type)
        if connector is None:
            raise PolicyRejectionError(f"Unsupported action type: {spec.action_type}")

        params = dict(spec.params)
        params = _resolve_contact_fields_for_spec(db, spec.action_type, params)

        hour_hint = params.pop("hour_hint", None)
        minute_hint = params.pop("minute_hint", None)
        date_hint = params.pop("date_hint", None)
        time_hint = params.pop("time_hint", None)
        conflict_options = params.pop("conflict_options", None)
        uncertainty_prompt = params.pop("uncertainty_prompt", None)
        params.pop("duration_explicit", None)
        params.pop("conflict_warning", None)
        params.pop("conflicting_events", None)

        cal_actions = [
            a for a in active_non_cancelled if a.action_type == ActionType.CALENDAR_CREATE_EVENT.value
        ]
        target_cal: ActionRecord | None = None
        if params.get("source_action_ref"):
            target_cal = next((a for a in cal_actions if a.id == params["source_action_ref"]), None)
        if target_cal is None and len(cal_actions) == 1:
            target_cal = cal_actions[0]
        elif target_cal is None and len(cal_actions) > 1 and spec.action_type == ActionType.CALENDAR_EXPORT_ICS.value:
            raise ValidationDomainError(
                "Multiple calendar events exist in this plan; please clarify which event to export as .ics."
            )

        dep_action_ids: list[str] = []
        data_dep_ids: list[str] = []

        if spec.action_type == ActionType.CALENDAR_EXPORT_ICS.value:
            if target_cal is None and not params.get("event_id"):
                raise ValidationDomainError(
                    "Cannot attach an .ics export because the active plan has no calendar event."
                )
            if target_cal is not None:
                cal_p = json.loads(target_cal.params_json)
                params["title"] = params.get("title") or cal_p.get("title")
                data_dep_ids = [target_cal.id]
                if target_cal.status == ActionStatus.COMPLETED.value and target_cal.external_ref:
                    params["event_id"] = target_cal.external_ref
                    params["source_action_ref"] = None
                else:
                    params["source_action_ref"] = target_cal.id
                    dep_action_ids = [target_cal.id]
        elif spec.action_type == ActionType.REMINDER_CREATE.value:
            params["timezone"] = params.get("timezone") or plan.timezone
            if params.get("offset_minutes") is None and target_cal is not None:
                prefs = db.scalars(select(InstallationPreference).limit(1)).first()
                if prefs is not None and getattr(prefs, "default_reminder_offset_minutes", None) is not None:
                    eff_off, _ = resolve_effective_reminder_offset(prefs=prefs, safe_default=None)
                    if eff_off is not None:
                        params["offset_minutes"] = eff_off
            if target_cal is not None and not params.get("remind_at_utc"):
                cal_p = json.loads(target_cal.params_json)
                params["source_action_ref"] = target_cal.id
                data_dep_ids = [target_cal.id]
                if target_cal.status != ActionStatus.COMPLETED.value:
                    dep_action_ids = [target_cal.id]
                if params.get("offset_minutes") is not None and cal_p.get("start_at_utc"):
                    up_start = datetime.fromisoformat(str(cal_p["start_at_utc"]))
                    params["remind_at_utc"] = (
                        up_start - timedelta(minutes=int(params["offset_minutes"]))
                    ).isoformat()
                    params["time_ambiguous"] = bool(cal_p.get("time_ambiguous", False))
        elif spec.action_type in {ActionType.WHATSAPP_PREPARE.value, ActionType.EMAIL_DRAFT.value}:
            if target_cal is not None:
                cal_p = json.loads(target_cal.params_json)
                params["source_action_ref"] = target_cal.id
                data_dep_ids = [target_cal.id]
                if cal_p.get("start_at_utc"):
                    up_dt = datetime.fromisoformat(str(cal_p["start_at_utc"]))
                    formatted_dt = _format_local_dt(up_dt, plan.timezone)
                    tmpl = params.get("message_template") or params.get("body_template")
                    if tmpl:
                        rendered = tmpl.replace("{datetime}", formatted_dt).replace(
                            "{time}", _format_local_time_only(up_dt, plan.timezone)
                        )
                        if spec.action_type == ActionType.WHATSAPP_PREPARE.value:
                            params["message"] = rendered
                        else:
                            params["body"] = rendered
        elif spec.action_type == ActionType.TASK_CREATE.value:
            params["timezone"] = params.get("timezone") or plan.timezone

        validated = _validate_params_or_domain_error(spec.action_type, params)
        dumped = validated.model_dump(mode="json")
        dumped.pop("action_type", None)

        act_id = new_id("act")
        next_order = max((a.execution_order for a in plan.actions), default=-1) + 1
        new_act = ActionRecord(
            id=act_id,
            plan_id=plan.id,
            plan_version=plan.current_version,
            action_type=spec.action_type,
            execution_order=next_order,
            params_json=json.dumps(dumped, sort_keys=True),
            params_hash=compute_params_hash(spec.action_type, dumped),
            depends_on_json=json.dumps(dep_action_ids),
            data_dependencies_json=json.dumps(data_dep_ids),
            required_capability=connector.required_capability,
            required_permission=connector.required_permission,
            requires_confirmation=connector.requires_confirmation,
            risk_level=connector.risk_level,
            status=ActionStatus.DRAFT.value,
            idempotency_key=f"{plan.id}:{act_id}:v{plan.current_version}",
            human_title=spec.human_title,
            human_description=spec.human_description,
        )
        _refresh_action_descriptions(new_act, dumped, plan.timezone)
        plan.actions.append(new_act)
        editable_actions.append(new_act)
        db.add(new_act)
        db.flush()

        clar_params = dict(dumped)
        if hour_hint is not None:
            clar_params["hour_hint"] = hour_hint
            clar_params["minute_hint"] = minute_hint or 0
        if date_hint is not None:
            clar_params["date_hint"] = date_hint
        if time_hint is not None:
            clar_params["time_hint"] = time_hint
        if conflict_options is not None:
            clar_params["conflict_options"] = conflict_options
        if uncertainty_prompt is not None:
            clar_params["uncertainty_prompt"] = uncertainty_prompt
        _create_clarification_if_needed(db, plan, new_act, clar_params)
        changes.append(f"Added '{new_act.human_title}'")
        return

    if corr.operation == "revert_last":
        if not targets:
            raise ValidationDomainError("No pending scheduled event or reminder found to revert.")
        reverted_any = False
        revs_desc = sorted(plan.revisions, key=lambda r: r.version, reverse=True)
        for a in targets:
            curr_p = json.loads(a.params_json)
            dt_field = "start_at_utc" if a.action_type == ActionType.CALENDAR_CREATE_EVENT.value else "remind_at_utc"
            curr_ts = curr_p.get(dt_field)
            prior_p: dict[str, Any] | None = None
            for rev in revs_desc:
                snap = _extract_revision_snapshot(rev.change_summary)
                if not snap or a.id not in snap:
                    continue
                cand_p = snap[a.id].get("p") or {}
                if cand_p.get(dt_field) and cand_p.get(dt_field) != curr_ts:
                    prior_p = cand_p
                    break
            if prior_p is None:
                continue
            for key in ("start_at_utc", "end_at_utc", "remind_at_utc", "offset_minutes", "date_missing", "time_ambiguous"):
                if key in prior_p:
                    curr_p[key] = prior_p[key]
            validated = validate_action_params(a.action_type, curr_p)
            dumped = validated.model_dump(mode="json")
            dumped.pop("action_type", None)
            a.params_json = json.dumps(dumped, sort_keys=True)
            a.params_hash = compute_params_hash(a.action_type, dumped)
            _refresh_action_descriptions(a, dumped, plan.timezone)
            invalidate_action_approvals(db, a.id, "Reverted to previous scheduled time")
            _propagate_downstream_dependencies(db, plan, a)
            reverted_any = True
            restored_dt = datetime.fromisoformat(str(dumped[dt_field])).astimezone(tz)
            changes.append(f"Reverted time to {restored_dt.strftime('%I:%M %p')}")
        if not reverted_any:
            raise ValidationDomainError("No previous scheduled time is available to restore.")
        return

    if corr.operation == "remove_action":
        removed_any = False
        for a in targets:
            if corr.exclude_recipient_query:
                p = json.loads(a.params_json)
                q = corr.exclude_recipient_query.lower()
                if q not in str(p.get("recipient_query", "")).lower() and q not in str(p.get("recipient_name", "")).lower():
                    continue
            a.status = ActionStatus.CANCELLED.value
            invalidate_action_approvals(db, a.id, "Action removed by user")
            for clr in plan.clarifications:
                if clr.action_id == a.id and clr.status == "pending":
                    clr.status = "cancelled"
            changes.append(f"Removed '{a.human_title}'")
            removed_any = True
        if not removed_any:
            raise ValidationDomainError("Could not find a matching pending action to remove.")
        return

    if corr.operation == "update_time" and corr.new_hour is not None:
        if not targets:
            raise ValidationDomainError("No pending scheduled event or reminder found to update time.")
        for a in targets:
            p = json.loads(a.params_json)
            field = "start_at_utc" if a.action_type == ActionType.CALENDAR_CREATE_EVENT.value else "remind_at_utc"
            existing_raw = p.get(field)
            if existing_raw:
                dt_existing = datetime.fromisoformat(str(existing_raw))
                if dt_existing.tzinfo is None:
                    dt_existing = dt_existing.replace(tzinfo=timezone.utc)
                base_local = dt_existing.astimezone(tz)
            else:
                orig_date, orig_date_missing, orig_kal_ambig = resolve_date_expression(
                    plan.source_transcript, reference_now_utc, plan.timezone
                )
                if orig_date is None or orig_date_missing or orig_kal_ambig:
                    raise ValidationDomainError(
                        "Please clarify or specify the date before updating the time."
                    )
                base_local = datetime.combine(orig_date, time(0, 0), tzinfo=tz)

            new_hour = corr.new_hour
            new_min = corr.new_minute or 0
            if new_hour < 0 or new_hour > 23 or new_min < 0 or new_min > 59:
                raise ValidationDomainError("Invalid time values in correction; hour must be 0-23 and minute 0-59.")
            if corr.new_meridiem == "pm" and new_hour < 12:
                new_hour += 12
            elif corr.new_meridiem == "am" and new_hour == 12:
                new_hour = 0
            elif corr.new_meridiem is None and 1 <= new_hour <= 12 and existing_raw:
                # Preserve existing AM/PM period when correcting e.g. "10 nahi, 11 baje"
                if base_local.hour >= 12 and new_hour < 12:
                    new_hour += 12

            new_utc, dst_nonexistent, _dst_ambig, dst_note, _dst_opts = _check_dst_transition(
                base_local.date(), new_hour, new_min, tz
            )
            if dst_nonexistent:
                raise ValidationDomainError(dst_note or "Requested time does not exist due to a Daylight Saving Time transition.")
            new_local = new_utc.astimezone(tz)
            p[field] = new_utc.isoformat()
            p["time_ambiguous"] = False
            if a.action_type == ActionType.CALENDAR_CREATE_EVENT.value:
                p["date_missing"] = False
                dur = int(p.get("duration_minutes") or 60)
                p["end_at_utc"] = (new_utc + timedelta(minutes=dur)).isoformat()

            validated = validate_action_params(a.action_type, p)
            dumped = validated.model_dump(mode="json")
            dumped.pop("action_type", None)
            a.params_json = json.dumps(dumped, sort_keys=True)
            a.params_hash = compute_params_hash(a.action_type, dumped)
            _refresh_action_descriptions(a, dumped, plan.timezone)
            invalidate_action_approvals(db, a.id, "Time updated by user")
            for clr in plan.clarifications:
                if clr.action_id == a.id and clr.field_name == "meridiem" and clr.status == "pending":
                    clr.status = "resolved"
            changes.append(f"Updated time to {new_local.strftime('%I:%M %p')}")
            _propagate_downstream_dependencies(db, plan, a)
        return

    if corr.operation == "update_date" and corr.new_date_expr:
        norm_expr = normalize_relative_date_expr(corr.new_date_expr)
        dt_res = resolve_datetime(norm_expr, reference_now_utc, plan.timezone)
        if dt_res.date_invalid:
            raise ValidationDomainError(dt_res.invalid_reason or f"Invalid date '{corr.new_date_expr}'.")
        new_date = dt_res.date_resolved
        if new_date is None or dt_res.date_missing or dt_res.kal_ambiguous:
            raise ValidationDomainError(f"Could not unambiguously resolve date '{corr.new_date_expr}'.")
        for a in targets:
            p = json.loads(a.params_json)
            field = "start_at_utc" if a.action_type == ActionType.CALENDAR_CREATE_EVENT.value else "remind_at_utc"
            existing_raw = p.get(field)
            if existing_raw:
                dt_existing = datetime.fromisoformat(str(existing_raw))
                if dt_existing.tzinfo is None:
                    dt_existing = dt_existing.replace(tzinfo=timezone.utc)
                base_local = dt_existing.astimezone(tz)
                target_h, target_m = base_local.hour, base_local.minute
            else:
                orig_h, orig_m, _orig_mer, orig_ambig = resolve_time_expression(plan.source_transcript)
                if orig_h is None:
                    raise ValidationDomainError(
                        "No time has been set yet; please specify a time along with the new date."
                    )
                target_h, target_m = orig_h, orig_m or 0
                if orig_ambig:
                    p["time_ambiguous"] = True
            new_utc, dst_nonexistent, _dst_ambig, dst_note, _dst_opts = _check_dst_transition(
                new_date, target_h, target_m, tz
            )
            if dst_nonexistent:
                raise ValidationDomainError(dst_note or "Requested date/time does not exist due to a Daylight Saving Time transition.")
            p[field] = new_utc.isoformat()
            if a.action_type == ActionType.CALENDAR_CREATE_EVENT.value:
                p["date_missing"] = False
                dur = int(p.get("duration_minutes") or 60)
                p["end_at_utc"] = (new_utc + timedelta(minutes=dur)).isoformat()

            validated = validate_action_params(a.action_type, p)
            dumped = validated.model_dump(mode="json")
            dumped.pop("action_type", None)
            a.params_json = json.dumps(dumped, sort_keys=True)
            a.params_hash = compute_params_hash(a.action_type, dumped)
            _refresh_action_descriptions(a, dumped, plan.timezone)
            invalidate_action_approvals(db, a.id, "Date updated by user")
            changes.append(f"Updated date to {new_date.isoformat()}")
            _propagate_downstream_dependencies(db, plan, a)
        return

    if corr.operation == "update_offset" and corr.new_offset_minutes is not None:
        if not targets:
            raise ValidationDomainError("No pending reminder found to update.")
        for a in targets:
            p = json.loads(a.params_json)
            p["offset_minutes"] = corr.new_offset_minutes
            src_id = p.get("source_action_ref")
            if src_id:
                src_act = next((x for x in plan.actions if x.id == src_id), None)
                if src_act:
                    src_p = json.loads(src_act.params_json)
                    if src_p.get("start_at_utc"):
                        src_dt = datetime.fromisoformat(str(src_p["start_at_utc"]))
                        p["remind_at_utc"] = (src_dt - timedelta(minutes=corr.new_offset_minutes)).isoformat()
            validated = validate_action_params(a.action_type, p)
            dumped = validated.model_dump(mode="json")
            dumped.pop("action_type", None)
            a.params_json = json.dumps(dumped, sort_keys=True)
            a.params_hash = compute_params_hash(a.action_type, dumped)
            _refresh_action_descriptions(a, dumped, plan.timezone)
            invalidate_action_approvals(db, a.id, "Reminder offset updated by user")
            changes.append(f"Updated reminder offset to {corr.new_offset_minutes} minutes before")
        return

    if corr.operation == "replace_recipient" and corr.new_recipient_query:
        if not targets:
            raise ValidationDomainError("No pending message action found to update recipient.")
        matched_targets = targets
        if corr.exclude_recipient_query and len(targets) > 1:
            ex_q = corr.exclude_recipient_query.lower()
            narrowed = [
                a for a in targets
                if ex_q in str(json.loads(a.params_json).get("recipient_query", "")).lower()
                or ex_q in str(json.loads(a.params_json).get("recipient_name", "")).lower()
            ]
            if narrowed:
                matched_targets = narrowed
        for a in matched_targets:
            p = json.loads(a.params_json)
            old_names = [
                str(p.get("recipient_query") or "").strip(),
                str(p.get("recipient_name") or "").strip(),
                str(p.get("recipient_name") or "").strip().split()[0] if p.get("recipient_name") else "",
            ]
            p["recipient_query"] = corr.new_recipient_query
            p["contact_id"] = None
            p["recipient_name"] = None
            if a.action_type == ActionType.WHATSAPP_PREPARE.value:
                p["phone_e164"] = None
            else:
                p["recipient_email"] = None
            p = _resolve_contact_fields_for_spec(db, a.action_type, p)
            new_first = (str(p.get("recipient_name") or corr.new_recipient_query)).split()[0]
            for old_n in [x for x in old_names if len(x) >= 2]:
                pat = re.compile(rf"\b{re.escape(old_n)}\b", re.IGNORECASE)
                for txt_key in ("message", "message_template", "body", "body_template"):
                    if p.get(txt_key):
                        p[txt_key] = pat.sub(new_first, str(p[txt_key]))
            validated = validate_action_params(a.action_type, p)
            dumped = validated.model_dump(mode="json")
            dumped.pop("action_type", None)
            a.params_json = json.dumps(dumped, sort_keys=True)
            a.params_hash = compute_params_hash(a.action_type, dumped)
            _refresh_action_descriptions(a, dumped, plan.timezone)
            invalidate_action_approvals(db, a.id, "Recipient updated by user")
            for clr in plan.clarifications:
                if clr.action_id == a.id and clr.status == "pending":
                    clr.status = "cancelled"
            _create_clarification_if_needed(db, plan, a, dumped)
            changes.append(f"Updated recipient to '{p.get('recipient_name') or corr.new_recipient_query}'")
        return

    raise ValidationDomainError(f"Could not apply correction '{corr.operation}' to the current plan.")


def _validate_params_or_domain_error(action_type: str, merged: dict[str, Any]):
    if merged.get("timezone"):
        try:
            ZoneInfo(str(merged["timezone"]))
        except ZoneInfoNotFoundError as exc:
            raise ValidationDomainError(f"Unknown timezone: {merged['timezone']}") from exc
    try:
        return validate_action_params(action_type, merged)
    except (ValidationError, ValueError) as exc:
        if isinstance(exc, ValidationError):
            errs = exc.errors()
            msg = str(errs[0].get("msg", "Invalid action parameters.")) if errs else "Invalid action parameters."
        else:
            msg = str(exc)
        raise ValidationDomainError(msg) from exc


def patch_action_params(
    db: Session,
    plan: Plan,
    action: ActionRecord,
    expected_plan_version: int,
    new_params: dict[str, Any],
) -> ActionRecord:
    """Explicit UI edit of a pending action's parameters with optimistic version check."""
    if not new_params:
        raise ValidationDomainError("At least one parameter must be provided to update an action.")
    if plan.current_version != expected_plan_version:
        raise StalePlanVersionError(expected_plan_version, plan.current_version)
    if action.status in {
        ActionStatus.COMPLETED.value,
        ActionStatus.AWAITING_USER_ACTION.value,
        ActionStatus.CANCELLED.value,
        ActionStatus.EXECUTING.value,
        ActionStatus.UNKNOWN_OUTCOME.value,
    }:
        raise ValidationDomainError("Cannot edit an action that has already executed or been cancelled.")

    from app.core.security import sanitize_single_line_text

    sanitized_new = {
        k: v
        for k, v in new_params.items()
        if k not in {"conflict_warning", "conflicting_events", "explanation", "duration_explicit", "metadata"}
    }
    if not sanitized_new:
        raise ValidationDomainError("At least one editable parameter must be provided to update an action.")
    merged = {**json.loads(action.params_json), **sanitized_new}
    for sl_field, sl_max in (("title", 200), ("subject", 300), ("recipient_query", 120)):
        if sl_field in new_params and merged.get(sl_field) is not None:
            cleaned_sl = sanitize_single_line_text(str(merged[sl_field]), sl_max)
            if not cleaned_sl:
                raise ValidationDomainError(f"Field '{sl_field}' cannot be empty.")
            merged[sl_field] = cleaned_sl
    if action.action_type == ActionType.WHATSAPP_PREPARE.value and merged.get("phone_e164"):
        from app.services.contacts import normalize_phone
        merged["phone_e164"] = normalize_phone(str(merged["phone_e164"]))
    if action.action_type == ActionType.EMAIL_DRAFT.value and merged.get("recipient_email"):
        from app.schemas.api import validate_email_field
        try:
            merged["recipient_email"] = validate_email_field(str(merged["recipient_email"]))
        except ValueError as exc:
            raise ValidationDomainError("Please enter a valid email address.") from exc

    if (
        action.action_type == ActionType.REMINDER_CREATE.value
        and merged.get("source_action_ref")
        and merged.get("offset_minutes") is not None
        and not merged.get("remind_at_utc")
    ):
        src_act = next((x for x in plan.actions if x.id == merged["source_action_ref"]), None)
        if src_act:
            src_p = json.loads(src_act.params_json)
            if src_p.get("start_at_utc"):
                src_dt = datetime.fromisoformat(str(src_p["start_at_utc"]))
                merged["remind_at_utc"] = (src_dt - timedelta(minutes=int(merged["offset_minutes"]))).isoformat()
                merged["time_ambiguous"] = bool(src_p.get("time_ambiguous", False))

    validated = _validate_params_or_domain_error(action.action_type, merged)
    dumped = validated.model_dump(mode="json")
    dumped.pop("action_type", None)

    plan.current_version += 1
    action.plan_version = plan.current_version
    action.params_json = json.dumps(dumped, sort_keys=True)
    action.params_hash = compute_params_hash(action.action_type, dumped)
    action.idempotency_key = f"{plan.id}:{action.id}:v{plan.current_version}"
    _, record_ctx, _ = resolve_record_edit_target(db, action.action_type, dict(dumped), plan.timezone)
    _refresh_action_descriptions(action, dumped, plan.timezone, record_ctx=record_ctx)
    invalidate_action_approvals(db, action.id, "Action parameters edited")

    now_utc = datetime.now(timezone.utc)
    for clr in plan.clarifications:
        if clr.action_id != action.id or clr.status != "pending":
            continue
        if (
            action.action_type == ActionType.CALENDAR_CREATE_EVENT.value
            and clr.field_name in {"meridiem", "start_at_utc"}
            and dumped.get("start_at_utc")
            and not dumped.get("date_missing")
            and not dumped.get("time_ambiguous")
        ):
            clr.status = "resolved"
            clr.resolved_at = now_utc
        elif (
            action.action_type == ActionType.REMINDER_CREATE.value
            and clr.field_name in {"meridiem", "reminder_offset_or_time"}
            and (dumped.get("remind_at_utc") or dumped.get("offset_minutes") is not None)
            and not dumped.get("time_ambiguous")
        ):
            clr.status = "resolved"
            clr.resolved_at = now_utc
        elif (
            action.action_type == ActionType.WHATSAPP_PREPARE.value
            and clr.field_name in {"contact_id", "recipient_contact_or_address"}
            and dumped.get("phone_e164")
        ):
            clr.status = "resolved"
            clr.resolved_at = now_utc
        elif (
            action.action_type == ActionType.EMAIL_DRAFT.value
            and clr.field_name in {"contact_id", "recipient_contact_or_address"}
            and dumped.get("recipient_email")
        ):
            clr.status = "resolved"
            clr.resolved_at = now_utc

    _propagate_downstream_dependencies(db, plan, action)

    for a in plan.actions:
        if a.id != action.id and a.status not in {
            ActionStatus.COMPLETED.value,
            ActionStatus.AWAITING_USER_ACTION.value,
            ActionStatus.CANCELLED.value,
        }:
            a.plan_version = plan.current_version
            a.idempotency_key = f"{plan.id}:{a.id}:v{plan.current_version}"

    recompute_plan_states(db, plan)
    db.add(
        PlanRevision(
            plan_id=plan.id,
            version=plan.current_version,
            source_text=f"UI edit on {action.human_title}",
            interpretation_mode="manual_edit",
            change_summary=_format_revision_summary(f"Edited parameters for '{action.human_title}'", plan),
        )
    )
    db.flush()
    return action

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.persistence.models import (
    ActionRecord,
    CalendarEvent,
    CompensatingActionRecord,
    ReminderItem,
    TaskItem,
)
from app.schemas.actions import ActionStatus, ActionType

_NON_REVERSIBLE_REASONS: dict[str, tuple[str, str]] = {
    ActionType.WHATSAPP_PREPARE.value: (
        "NON_REVERSIBLE_WHATSAPP_PREPARE",
        "WhatsApp drafts only prepare a chat link and do not send automatically; once opened or shared externally, AutoCore cannot recall the message.",
    ),
    ActionType.EMAIL_DRAFT.value: (
        "NON_REVERSIBLE_EMAIL_DRAFT",
        "Email drafts are saved locally for manual review and sending; AutoCore cannot recall any message once opened or sent in your email client.",
    ),
    ActionType.CALENDAR_EXPORT_ICS.value: (
        "NON_REVERSIBLE_CALENDAR_EXPORT",
        "Exported .ics files may already be downloaded or imported into an external calendar application and cannot be recalled.",
    ),
}

_EDIT_ACTION_TYPES = frozenset({
    ActionType.TASK_COMPLETE.value,
    ActionType.TASK_REOPEN.value,
    ActionType.TASK_RENAME.value,
    ActionType.CALENDAR_RESCHEDULE.value,
    ActionType.REMINDER_RESCHEDULE.value,
    ActionType.REMINDER_CANCEL.value,
})


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _parse_expected_dt(raw: datetime | str | None) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        parsed = datetime.fromisoformat(raw)
        return _ensure_utc(parsed)
    return _ensure_utc(raw)


@dataclass(slots=True)
class _UndoEvaluation:
    eligible: bool
    reversible: bool
    already_reverted: bool
    target_type: str
    target_id: str
    target_title: str | None
    target_updated_at: datetime | None
    reason_code: str | None = None
    explanation: str = ""
    existing_record: CompensatingActionRecord | None = None
    target_obj: Any = None
    linked_reminders: list[ReminderItem] | None = None


def _has_intervening_edit_action(
    db: Session,
    origin_action: ActionRecord,
    target_id: str,
) -> bool:
    later_actions = list(
        db.scalars(
            select(ActionRecord).where(
                ActionRecord.id != origin_action.id,
                ActionRecord.external_ref == target_id,
                ActionRecord.status == ActionStatus.COMPLETED.value,
                ActionRecord.action_type.in_(_EDIT_ACTION_TYPES),
            )
        ).all()
    )
    origin_ts = _ensure_utc(origin_action.updated_at or origin_action.created_at)
    for act in later_actions:
        act_ts = _ensure_utc(act.updated_at or act.created_at)
        if act_ts >= origin_ts:
            return True
    return False


def _evaluate_undo(
    db: Session,
    action: ActionRecord,
    expected_target_updated_at: datetime | str | None = None,
    *,
    cancel_linked_reminders: bool = False,
) -> _UndoEvaluation:
    existing_completed = db.scalars(
        select(CompensatingActionRecord).where(
            CompensatingActionRecord.action_id == action.id,
            CompensatingActionRecord.status == "completed",
        )
    ).first()
    if existing_completed is not None:
        return _UndoEvaluation(
            eligible=False,
            reversible=True,
            already_reverted=True,
            target_type=existing_completed.target_type,
            target_id=existing_completed.target_id,
            target_title=action.human_title,
            target_updated_at=None,
            reason_code="ALREADY_REVERTED",
            explanation="This action has already been undone.",
            existing_record=existing_completed,
        )

    if action.status == ActionStatus.UNKNOWN_OUTCOME.value:
        return _UndoEvaluation(
            eligible=False,
            reversible=False,
            already_reverted=False,
            target_type="unknown",
            target_id=action.external_ref or action.id,
            target_title=action.human_title,
            target_updated_at=None,
            reason_code="UNKNOWN_OUTCOME_NOT_REVERSIBLE",
            explanation="This action has an unknown execution outcome and cannot be automatically undone; verify its state manually before taking further action.",
        )

    if action.action_type in _NON_REVERSIBLE_REASONS:
        code, msg = _NON_REVERSIBLE_REASONS[action.action_type]
        return _UndoEvaluation(
            eligible=False,
            reversible=False,
            already_reverted=False,
            target_type=action.action_type,
            target_id=action.external_ref or action.id,
            target_title=action.human_title,
            target_updated_at=None,
            reason_code=code,
            explanation=msg,
        )

    if action.status != ActionStatus.COMPLETED.value:
        return _UndoEvaluation(
            eligible=False,
            reversible=False,
            already_reverted=False,
            target_type=action.action_type,
            target_id=action.external_ref or action.id,
            target_title=action.human_title,
            target_updated_at=None,
            reason_code="ACTION_NOT_COMPLETED",
            explanation=f"Only completed actions can be undone (current status: '{action.status}').",
        )

    expected_dt = _parse_expected_dt(expected_target_updated_at)
    payload = json.loads(action.result_payload_json or "{}")
    params = json.loads(action.params_json or "{}")

    if action.action_type == ActionType.TASK_CREATE.value:
        task_id = action.external_ref or payload.get("task_id")
        task = db.get(TaskItem, task_id) if task_id else None
        if task is None:
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="task",
                target_id=task_id or action.id,
                target_title=action.human_title,
                target_updated_at=None,
                reason_code="TARGET_NOT_FOUND",
                explanation="The created task no longer exists.",
            )
        actual_updated = _ensure_utc(task.updated_at)
        if task.status != "pending":
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="task",
                target_id=task.id,
                target_title=task.title,
                target_updated_at=actual_updated,
                reason_code="TARGET_STATE_CHANGED",
                explanation=f"Cannot undo task creation because task status is '{task.status}' instead of 'pending'.",
            )
        orig_title = payload.get("title") or params.get("title")
        if (
            (expected_dt is not None and actual_updated != expected_dt)
            or (orig_title is not None and task.title != str(orig_title).strip())
            or _has_intervening_edit_action(db, action, task.id)
            or (actual_updated - _ensure_utc(task.created_at)) > timedelta(seconds=1)
        ):
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="task",
                target_id=task.id,
                target_title=task.title,
                target_updated_at=actual_updated,
                reason_code="INTERVENING_EDIT",
                explanation="Task was modified after creation; bounded undo will not overwrite intervening edits.",
            )
        return _UndoEvaluation(
            eligible=True,
            reversible=True,
            already_reverted=False,
            target_type="task",
            target_id=task.id,
            target_title=task.title,
            target_updated_at=actual_updated,
            target_obj=task,
        )

    if action.action_type == ActionType.REMINDER_CREATE.value:
        rem_id = action.external_ref or payload.get("reminder_id")
        rem = db.get(ReminderItem, rem_id) if rem_id else None
        if rem is None:
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="reminder",
                target_id=rem_id or action.id,
                target_title=action.human_title,
                target_updated_at=None,
                reason_code="TARGET_NOT_FOUND",
                explanation="The created reminder no longer exists.",
            )
        actual_updated = _ensure_utc(rem.updated_at)
        if rem.status != "scheduled":
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="reminder",
                target_id=rem.id,
                target_title=rem.title,
                target_updated_at=actual_updated,
                reason_code="TARGET_STATE_CHANGED",
                explanation=f"Cannot undo reminder creation because reminder status is '{rem.status}' instead of 'scheduled'.",
            )
        if (
            (expected_dt is not None and actual_updated != expected_dt)
            or _has_intervening_edit_action(db, action, rem.id)
            or (actual_updated - _ensure_utc(rem.created_at)) > timedelta(seconds=1)
        ):
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="reminder",
                target_id=rem.id,
                target_title=rem.title,
                target_updated_at=actual_updated,
                reason_code="INTERVENING_EDIT",
                explanation="Reminder was modified after creation; bounded undo will not overwrite intervening edits.",
            )
        return _UndoEvaluation(
            eligible=True,
            reversible=True,
            already_reverted=False,
            target_type="reminder",
            target_id=rem.id,
            target_title=rem.title,
            target_updated_at=actual_updated,
            target_obj=rem,
        )

    if action.action_type == ActionType.CALENDAR_CREATE_EVENT.value:
        evt_id = action.external_ref or payload.get("event_id")
        evt = db.get(CalendarEvent, evt_id) if evt_id else None
        if evt is None:
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="calendar_event",
                target_id=evt_id or action.id,
                target_title=action.human_title,
                target_updated_at=None,
                reason_code="TARGET_NOT_FOUND",
                explanation="The created calendar event no longer exists.",
            )
        actual_updated = _ensure_utc(evt.updated_at)
        if evt.status != "confirmed":
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="calendar_event",
                target_id=evt.id,
                target_title=evt.title,
                target_updated_at=actual_updated,
                reason_code="TARGET_STATE_CHANGED",
                explanation=f"Cannot undo event creation because event status is '{evt.status}' instead of 'confirmed'.",
            )
        if (
            (expected_dt is not None and actual_updated != expected_dt)
            or _has_intervening_edit_action(db, action, evt.id)
            or (actual_updated - _ensure_utc(evt.created_at)) > timedelta(seconds=1)
        ):
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="calendar_event",
                target_id=evt.id,
                target_title=evt.title,
                target_updated_at=actual_updated,
                reason_code="INTERVENING_EDIT",
                explanation="Calendar event was modified after creation; bounded undo will not overwrite intervening edits.",
            )
        linked_rems = list(
            db.scalars(
                select(ReminderItem).where(
                    ReminderItem.linked_event_id == evt.id,
                    ReminderItem.status == "scheduled",
                )
            ).all()
        )
        if linked_rems and not cancel_linked_reminders:
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="calendar_event",
                target_id=evt.id,
                target_title=evt.title,
                target_updated_at=actual_updated,
                reason_code="LINKED_ACTIVE_REMINDERS",
                explanation="Cannot cancel calendar event while active scheduled reminder(s) reference it; cancel the linked reminder(s) first or pass cancel_linked_reminders=True.",
                linked_reminders=linked_rems,
            )
        return _UndoEvaluation(
            eligible=True,
            reversible=True,
            already_reverted=False,
            target_type="calendar_event",
            target_id=evt.id,
            target_title=evt.title,
            target_updated_at=actual_updated,
            target_obj=evt,
            linked_reminders=linked_rems,
        )

    if action.action_type == ActionType.TASK_COMPLETE.value:
        task_id = action.external_ref or payload.get("task_id")
        task = db.get(TaskItem, task_id) if task_id else None
        if task is None:
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="task_completion",
                target_id=task_id or action.id,
                target_title=action.human_title,
                target_updated_at=None,
                reason_code="TARGET_NOT_FOUND",
                explanation="The completed task no longer exists.",
            )
        actual_updated = _ensure_utc(task.updated_at)
        if task.status != "completed":
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="task_completion",
                target_id=task.id,
                target_title=task.title,
                target_updated_at=actual_updated,
                reason_code="TARGET_STATE_CHANGED",
                explanation=f"Cannot revert task completion because task status is '{task.status}' instead of 'completed'.",
            )
        if (
            (expected_dt is not None and actual_updated != expected_dt)
            or _has_intervening_edit_action(db, action, task.id)
        ):
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="task_completion",
                target_id=task.id,
                target_title=task.title,
                target_updated_at=actual_updated,
                reason_code="INTERVENING_EDIT",
                explanation="Task was modified after completion; bounded undo will not overwrite intervening edits.",
            )
        return _UndoEvaluation(
            eligible=True,
            reversible=True,
            already_reverted=False,
            target_type="task_completion",
            target_id=task.id,
            target_title=task.title,
            target_updated_at=actual_updated,
            target_obj=task,
        )

    return _UndoEvaluation(
        eligible=False,
        reversible=False,
        already_reverted=False,
        target_type=action.action_type,
        target_id=action.external_ref or action.id,
        target_title=action.human_title,
        target_updated_at=None,
        reason_code="ACTION_TYPE_NOT_SUPPORTED_FOR_UNDO",
        explanation=f"Bounded compensating undo is not supported for action type '{action.action_type}'.",
    )


def filter_undo_candidates(
    candidates: list[dict[str, Any]],
    target_type: str | None = None,
    entity_query: str | None = None,
) -> list[dict[str, Any]]:
    """Strictly filter eligible undo candidates without ever falling back to unrelated targets."""
    filtered = list(candidates)
    if target_type is not None:
        tt = target_type.strip().lower()
        if tt and tt != "last_action":
            filtered = [c for c in filtered if str(c.get("target_type") or "").strip().lower() == tt]
    if entity_query is not None:
        ql = entity_query.strip().lower()
        if ql:
            filtered = [
                c
                for c in filtered
                if ql in str(c.get("target_title") or "").lower()
                or ql in str(c.get("human_title") or "").lower()
            ]
    return filtered


def list_eligible_undo_targets(
    db: Session,
    limit: int = 20,
    *,
    target_type: str | None = None,
    entity_query: str | None = None,
) -> list[dict[str, Any]]:
    """List recent completed actions eligible for bounded compensating undo."""
    bounded_limit = max(1, min(int(limit), 100))
    has_filters = bool(
        (target_type and target_type.strip().lower() not in {"", "last_action"})
        or (entity_query and entity_query.strip())
    )
    scan_limit = max(bounded_limit * 10, 500) if has_filters else bounded_limit * 2
    actions = list(
        db.scalars(
            select(ActionRecord)
            .where(ActionRecord.status == ActionStatus.COMPLETED.value)
            .order_by(desc(ActionRecord.updated_at))
            .limit(scan_limit)
        ).all()
    )
    eligible: list[dict[str, Any]] = []
    for act in actions:
        ev = _evaluate_undo(db, act)
        if ev.eligible:
            candidate = {
                "action_id": act.id,
                "plan_id": act.plan_id,
                "action_type": act.action_type,
                "human_title": act.human_title,
                "target_type": ev.target_type,
                "target_id": ev.target_id,
                "target_title": ev.target_title,
                "target_updated_at": ev.target_updated_at.isoformat() if ev.target_updated_at else None,
                "completed_at": _ensure_utc(act.updated_at).isoformat(),
            }
            if has_filters and not filter_undo_candidates([candidate], target_type=target_type, entity_query=entity_query):
                continue
            eligible.append(candidate)
            if len(eligible) >= bounded_limit:
                break
    return eligible


def execute_compensating_undo(
    db: Session,
    action_id: str,
    expected_target_updated_at: datetime | str | None = None,
    *,
    cancel_linked_reminders: bool = False,
) -> dict[str, Any]:
    """Execute bounded, idempotent compensating undo while preserving full plan/execution history."""
    action = db.get(ActionRecord, action_id)
    if action is None:
        raise NotFoundError("Action", action_id)

    ev = _evaluate_undo(
        db,
        action,
        expected_target_updated_at=expected_target_updated_at,
        cancel_linked_reminders=cancel_linked_reminders,
    )

    if ev.already_reverted and ev.existing_record is not None:
        return {
            "status": "already_reverted",
            "reversible": True,
            "already_reverted": True,
            "compensating_action_id": ev.existing_record.id,
            "action_id": action.id,
            "plan_id": action.plan_id,
            "target_type": ev.existing_record.target_type,
            "target_id": ev.existing_record.target_id,
            "summary": ev.existing_record.summary,
            "explanation": ev.explanation,
        }

    if not ev.eligible:
        rej = CompensatingActionRecord(
            plan_id=action.plan_id,
            action_id=action.id,
            target_type=ev.target_type,
            target_id=ev.target_id,
            previous_state_json=json.dumps({"action_status": action.status}),
            status="rejected",
            summary=ev.explanation,
        )
        db.add(rej)
        db.flush()
        return {
            "status": "rejected",
            "reversible": False,
            "already_reverted": False,
            "compensating_action_id": rej.id,
            "action_id": action.id,
            "plan_id": action.plan_id,
            "target_type": ev.target_type,
            "target_id": ev.target_id,
            "reason_code": ev.reason_code,
            "explanation": ev.explanation,
        }

    target = ev.target_obj
    if ev.target_type == "task":
        prev_state = {"status": target.status, "title": target.title}
        target.status = "cancelled"
        summary = f"Undid task creation: marked task '{target.title}' as cancelled."
    elif ev.target_type == "reminder":
        prev_state = {"status": target.status, "title": target.title}
        target.status = "cancelled"
        summary = f"Undid reminder creation: marked reminder '{target.title}' as cancelled."
    elif ev.target_type == "calendar_event":
        cancelled_rem_ids: list[str] = []
        if cancel_linked_reminders and ev.linked_reminders:
            for rem in ev.linked_reminders:
                rem.status = "cancelled"
                cancelled_rem_ids.append(rem.id)
        prev_state = {
            "status": target.status,
            "title": target.title,
            "cancelled_linked_reminder_ids": cancelled_rem_ids,
        }
        target.status = "cancelled"
        summary = f"Undid calendar event creation: marked event '{target.title}' as cancelled."
    elif ev.target_type == "task_completion":
        prev_state = {
            "status": target.status,
            "completed_at": _ensure_utc(target.completed_at).isoformat() if target.completed_at else None,
        }
        target.status = "pending"
        target.completed_at = None
        summary = f"Undid task completion: reverted task '{target.title}' to pending."
    else:  # pragma: no cover - defensive fallback
        raise ValueError(f"Unexpected undo target_type: {ev.target_type}")

    rec = CompensatingActionRecord(
        plan_id=action.plan_id,
        action_id=action.id,
        target_type=ev.target_type,
        target_id=ev.target_id,
        previous_state_json=json.dumps(prev_state),
        status="completed",
        summary=summary,
    )
    db.add(rec)
    db.flush()

    return {
        "status": "completed",
        "reversible": True,
        "already_reverted": False,
        "compensating_action_id": rec.id,
        "action_id": action.id,
        "plan_id": action.plan_id,
        "target_type": ev.target_type,
        "target_id": ev.target_id,
        "summary": summary,
    }

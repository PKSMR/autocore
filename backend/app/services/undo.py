from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import desc, select, update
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

_COMPENSATION_OPERATIONS: dict[str, str] = {
    ActionType.TASK_CREATE.value: "cancel_created_task",
    ActionType.REMINDER_CREATE.value: "cancel_created_reminder",
    ActionType.CALENDAR_CREATE_EVENT.value: "cancel_created_calendar_event",
    ActionType.TASK_COMPLETE.value: "revert_task_completion",
}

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
    target_revision: int | None = None
    state_fingerprint: str | None = None
    reason_code: str | None = None
    explanation: str = ""
    existing_record: CompensatingActionRecord | None = None
    target_obj: Any = None
    linked_reminders: list[ReminderItem] | None = None
    compensation_operation: str = ""
    linked_revisions: dict[str, dict[str, Any]] | None = None


def _iso_or_none(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return _ensure_utc(dt).isoformat()


def _compute_undo_state_fingerprint(
    action: ActionRecord,
    target_type: str,
    target_obj: Any,
    linked_reminders: list[ReminderItem] | None = None,
    *,
    cancel_linked_reminders: bool = False,
) -> tuple[int, str, dict[str, dict[str, Any]]]:
    """Compute canonical target revision and SHA-256 fingerprint covering full bound undo state."""
    rev = int(getattr(target_obj, "revision", 1) or 1)
    linked_revs: dict[str, dict[str, Any]] = {}
    if target_type in {"task", "task_completion"}:
        state_obj: dict[str, Any] = {
            "title": target_obj.title,
            "description": target_obj.description,
            "due_at_utc": _iso_or_none(target_obj.due_at_utc),
            "timezone": target_obj.timezone,
            "status": target_obj.status,
            "completed_at": _iso_or_none(target_obj.completed_at),
        }
    elif target_type == "reminder":
        state_obj = {
            "title": target_obj.title,
            "remind_at_utc": _iso_or_none(target_obj.remind_at_utc),
            "timezone": target_obj.timezone,
            "offset_minutes": target_obj.offset_minutes,
            "linked_event_id": target_obj.linked_event_id,
            "linked_task_id": target_obj.linked_task_id,
            "status": target_obj.status,
            "delivered_at": _iso_or_none(target_obj.delivered_at),
        }
    elif target_type == "calendar_event":
        for rem in sorted(linked_reminders or [], key=lambda r: r.id):
            linked_revs[rem.id] = {
                "revision": int(getattr(rem, "revision", 1) or 1),
                "status": rem.status,
                "remind_at_utc": _iso_or_none(rem.remind_at_utc),
            }
        state_obj = {
            "title": target_obj.title,
            "start_at_utc": _iso_or_none(target_obj.start_at_utc),
            "end_at_utc": _iso_or_none(target_obj.end_at_utc),
            "timezone": target_obj.timezone,
            "location": target_obj.location,
            "description": target_obj.description,
            "status": target_obj.status,
            "linked_revisions": linked_revs,
        }
    else:
        state_obj = {"id": str(getattr(target_obj, "id", ""))}

    canonical = {
        "action_id": action.id,
        "action_type": action.action_type,
        "operation": _COMPENSATION_OPERATIONS.get(action.action_type, action.action_type),
        "target_type": target_type,
        "target_id": str(target_obj.id),
        "target_revision": rev,
        "cancel_linked_reminders": bool(cancel_linked_reminders),
        "state": state_obj,
    }
    digest = hashlib.sha256(
        json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return rev, digest, linked_revs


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
    expected_target_revision: int | None = None,
    expected_state_fingerprint: str | None = None,
    cancel_linked_reminders: bool = False,
) -> _UndoEvaluation:
    existing_completed = db.scalars(
        select(CompensatingActionRecord)
        .where(
            CompensatingActionRecord.action_id == action.id,
            CompensatingActionRecord.status == "completed",
        )
        .execution_options(populate_existing=True)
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
    op_name = _COMPENSATION_OPERATIONS.get(action.action_type, "")

    if action.action_type == ActionType.TASK_CREATE.value:
        task_id = action.external_ref or payload.get("task_id")
        task = (
            db.scalars(
                select(TaskItem)
                .where(TaskItem.id == task_id)
                .execution_options(populate_existing=True)
            ).first()
            if task_id
            else None
        )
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
        actual_rev, actual_fp, linked_revs = _compute_undo_state_fingerprint(
            action,
            "task",
            task,
            cancel_linked_reminders=cancel_linked_reminders,
        )
        if task.status != "pending":
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="task",
                target_id=task.id,
                target_title=task.title,
                target_updated_at=actual_updated,
                target_revision=actual_rev,
                state_fingerprint=actual_fp,
                reason_code="TARGET_STATE_CHANGED",
                explanation=f"Cannot undo task creation because task status is '{task.status}' instead of 'pending'.",
            )
        orig_title = payload.get("title") or params.get("title")
        baseline_rev = int(payload.get("target_revision") or 1)
        if (
            actual_rev != baseline_rev
            or (expected_target_revision is not None and actual_rev != int(expected_target_revision))
            or (
                expected_state_fingerprint is not None
                and not hmac.compare_digest(actual_fp, str(expected_state_fingerprint))
            )
            or (expected_dt is not None and actual_updated != expected_dt)
            or (orig_title is not None and task.title != str(orig_title).strip())
            or _has_intervening_edit_action(db, action, task.id)
        ):
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="task",
                target_id=task.id,
                target_title=task.title,
                target_updated_at=actual_updated,
                target_revision=actual_rev,
                state_fingerprint=actual_fp,
                reason_code="INTERVENING_EDIT",
                explanation="Task was modified after creation or review; bounded undo will not overwrite intervening edits.",
            )
        return _UndoEvaluation(
            eligible=True,
            reversible=True,
            already_reverted=False,
            target_type="task",
            target_id=task.id,
            target_title=task.title,
            target_updated_at=actual_updated,
            target_revision=actual_rev,
            state_fingerprint=actual_fp,
            target_obj=task,
            compensation_operation=op_name,
            linked_revisions=linked_revs,
        )

    if action.action_type == ActionType.REMINDER_CREATE.value:
        rem_id = action.external_ref or payload.get("reminder_id")
        rem = (
            db.scalars(
                select(ReminderItem)
                .where(ReminderItem.id == rem_id)
                .execution_options(populate_existing=True)
            ).first()
            if rem_id
            else None
        )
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
        actual_rev, actual_fp, linked_revs = _compute_undo_state_fingerprint(
            action,
            "reminder",
            rem,
            cancel_linked_reminders=cancel_linked_reminders,
        )
        if rem.status != "scheduled":
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="reminder",
                target_id=rem.id,
                target_title=rem.title,
                target_updated_at=actual_updated,
                target_revision=actual_rev,
                state_fingerprint=actual_fp,
                reason_code="TARGET_STATE_CHANGED",
                explanation=f"Cannot undo reminder creation because reminder status is '{rem.status}' instead of 'scheduled'.",
            )
        baseline_rev = int(payload.get("target_revision") or 1)
        if (
            actual_rev != baseline_rev
            or (expected_target_revision is not None and actual_rev != int(expected_target_revision))
            or (
                expected_state_fingerprint is not None
                and not hmac.compare_digest(actual_fp, str(expected_state_fingerprint))
            )
            or (expected_dt is not None and actual_updated != expected_dt)
            or _has_intervening_edit_action(db, action, rem.id)
        ):
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="reminder",
                target_id=rem.id,
                target_title=rem.title,
                target_updated_at=actual_updated,
                target_revision=actual_rev,
                state_fingerprint=actual_fp,
                reason_code="INTERVENING_EDIT",
                explanation="Reminder was modified after creation or review; bounded undo will not overwrite intervening edits.",
            )
        return _UndoEvaluation(
            eligible=True,
            reversible=True,
            already_reverted=False,
            target_type="reminder",
            target_id=rem.id,
            target_title=rem.title,
            target_updated_at=actual_updated,
            target_revision=actual_rev,
            state_fingerprint=actual_fp,
            target_obj=rem,
            compensation_operation=op_name,
            linked_revisions=linked_revs,
        )

    if action.action_type == ActionType.CALENDAR_CREATE_EVENT.value:
        evt_id = action.external_ref or payload.get("event_id")
        evt = (
            db.scalars(
                select(CalendarEvent)
                .where(CalendarEvent.id == evt_id)
                .execution_options(populate_existing=True)
            ).first()
            if evt_id
            else None
        )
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
        linked_rems = list(
            db.scalars(
                select(ReminderItem)
                .where(
                    ReminderItem.linked_event_id == evt.id,
                    ReminderItem.status == "scheduled",
                )
                .execution_options(populate_existing=True)
            ).all()
        )
        actual_updated = _ensure_utc(evt.updated_at)
        actual_rev, actual_fp, linked_revs = _compute_undo_state_fingerprint(
            action,
            "calendar_event",
            evt,
            linked_rems,
            cancel_linked_reminders=cancel_linked_reminders,
        )
        if evt.status != "confirmed":
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="calendar_event",
                target_id=evt.id,
                target_title=evt.title,
                target_updated_at=actual_updated,
                target_revision=actual_rev,
                state_fingerprint=actual_fp,
                reason_code="TARGET_STATE_CHANGED",
                explanation=f"Cannot undo event creation because event status is '{evt.status}' instead of 'confirmed'.",
            )
        baseline_rev = int(payload.get("target_revision") or 1)
        if (
            actual_rev != baseline_rev
            or (expected_target_revision is not None and actual_rev != int(expected_target_revision))
            or (
                expected_state_fingerprint is not None
                and not hmac.compare_digest(actual_fp, str(expected_state_fingerprint))
            )
            or (expected_dt is not None and actual_updated != expected_dt)
            or _has_intervening_edit_action(db, action, evt.id)
        ):
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="calendar_event",
                target_id=evt.id,
                target_title=evt.title,
                target_updated_at=actual_updated,
                target_revision=actual_rev,
                state_fingerprint=actual_fp,
                reason_code="INTERVENING_EDIT",
                explanation="Calendar event or linked dependency was modified after creation or review; bounded undo will not overwrite intervening edits.",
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
                target_revision=actual_rev,
                state_fingerprint=actual_fp,
                reason_code="LINKED_ACTIVE_REMINDERS",
                explanation="Cannot cancel calendar event while active scheduled reminder(s) reference it; cancel the linked reminder(s) first or pass cancel_linked_reminders=True.",
                linked_reminders=linked_rems,
                compensation_operation=op_name,
                linked_revisions=linked_revs,
            )
        return _UndoEvaluation(
            eligible=True,
            reversible=True,
            already_reverted=False,
            target_type="calendar_event",
            target_id=evt.id,
            target_title=evt.title,
            target_updated_at=actual_updated,
            target_revision=actual_rev,
            state_fingerprint=actual_fp,
            target_obj=evt,
            linked_reminders=linked_rems,
            compensation_operation=op_name,
            linked_revisions=linked_revs,
        )

    if action.action_type == ActionType.TASK_COMPLETE.value:
        task_id = action.external_ref or payload.get("task_id")
        task = (
            db.scalars(
                select(TaskItem)
                .where(TaskItem.id == task_id)
                .execution_options(populate_existing=True)
            ).first()
            if task_id
            else None
        )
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
        actual_rev, actual_fp, linked_revs = _compute_undo_state_fingerprint(
            action,
            "task_completion",
            task,
            cancel_linked_reminders=cancel_linked_reminders,
        )
        if task.status != "completed":
            return _UndoEvaluation(
                eligible=False,
                reversible=False,
                already_reverted=False,
                target_type="task_completion",
                target_id=task.id,
                target_title=task.title,
                target_updated_at=actual_updated,
                target_revision=actual_rev,
                state_fingerprint=actual_fp,
                reason_code="TARGET_STATE_CHANGED",
                explanation=f"Cannot revert task completion because task status is '{task.status}' instead of 'completed'.",
            )
        post_rev = payload.get("target_revision")
        if (
            (post_rev is not None and actual_rev != int(post_rev))
            or (expected_target_revision is not None and actual_rev != int(expected_target_revision))
            or (
                expected_state_fingerprint is not None
                and not hmac.compare_digest(actual_fp, str(expected_state_fingerprint))
            )
            or (expected_dt is not None and actual_updated != expected_dt)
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
                target_revision=actual_rev,
                state_fingerprint=actual_fp,
                reason_code="INTERVENING_EDIT",
                explanation="Task was modified after completion or review; bounded undo will not overwrite intervening edits.",
            )
        return _UndoEvaluation(
            eligible=True,
            reversible=True,
            already_reverted=False,
            target_type="task_completion",
            target_id=task.id,
            target_title=task.title,
            target_updated_at=actual_updated,
            target_revision=actual_rev,
            state_fingerprint=actual_fp,
            target_obj=task,
            compensation_operation=op_name,
            linked_revisions=linked_revs,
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


def _build_candidate_dict(db: Session, act: ActionRecord, ev: _UndoEvaluation) -> dict[str, Any]:
    target = ev.target_obj
    desc_txt: str | None = None
    sched_iso: str | None = None
    tz_val: str | None = None
    created_iso: str | None = None
    status_val: str | None = None
    linked_summary: str | None = None

    if target is not None:
        status_val = getattr(target, "status", None)
        tz_val = getattr(target, "timezone", None)
        created_iso = _iso_or_none(getattr(target, "created_at", None))
        if ev.target_type in {"task", "task_completion"}:
            raw_desc = getattr(target, "description", None)
            desc_txt = raw_desc[:160] if raw_desc else None
            sched_iso = _iso_or_none(getattr(target, "due_at_utc", None))
            linked_rems_cnt = len(
                list(
                    db.scalars(
                        select(ReminderItem.id).where(
                            ReminderItem.linked_task_id == target.id,
                            ReminderItem.status == "scheduled",
                        )
                    ).all()
                )
            )
            if linked_rems_cnt:
                linked_summary = f"{linked_rems_cnt} linked active reminder(s)"
        elif ev.target_type == "reminder":
            sched_iso = _iso_or_none(getattr(target, "remind_at_utc", None))
            if getattr(target, "linked_event_id", None):
                linked_summary = f"Linked to event {target.linked_event_id}"
            elif getattr(target, "linked_task_id", None):
                linked_summary = f"Linked to task {target.linked_task_id}"
        elif ev.target_type == "calendar_event":
            raw_loc = getattr(target, "location", None)
            raw_desc = getattr(target, "description", None)
            desc_txt = (raw_loc or raw_desc or "")[:160] or None
            sched_iso = _iso_or_none(getattr(target, "start_at_utc", None))
            if ev.linked_reminders:
                linked_summary = f"{len(ev.linked_reminders)} linked scheduled reminder(s)"

    return {
        "action_id": act.id,
        "plan_id": act.plan_id,
        "action_type": act.action_type,
        "human_title": act.human_title,
        "target_type": ev.target_type,
        "target_id": ev.target_id,
        "target_title": ev.target_title,
        "target_description": desc_txt,
        "target_status": status_val,
        "target_scheduled_at_utc": sched_iso,
        "target_timezone": tz_val,
        "target_created_at": created_iso,
        "target_revision": ev.target_revision,
        "target_updated_at": ev.target_updated_at.isoformat() if ev.target_updated_at else None,
        "compensation_operation": ev.compensation_operation,
        "linked_summary": linked_summary,
        "completed_at": _ensure_utc(act.updated_at).isoformat(),
    }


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
            candidate = _build_candidate_dict(db, act, ev)
            if has_filters and not filter_undo_candidates([candidate], target_type=target_type, entity_query=entity_query):
                continue
            eligible.append(candidate)
            if len(eligible) >= bounded_limit:
                break
    return eligible


def build_undo_proposal_binding(
    db: Session,
    action_id: str,
    *,
    expected_target_revision: int | None = None,
    expected_target_updated_at: datetime | str | None = None,
    cancel_linked_reminders: bool = False,
) -> tuple[dict[str, Any], _UndoEvaluation]:
    """Evaluate undo eligibility fresh from DB and construct a cryptographic state binding."""
    action = db.scalars(
        select(ActionRecord)
        .where(ActionRecord.id == action_id)
        .execution_options(populate_existing=True)
    ).first()
    if action is None:
        raise NotFoundError("Action", action_id)

    ev = _evaluate_undo(
        db,
        action,
        expected_target_updated_at=expected_target_updated_at,
        expected_target_revision=expected_target_revision,
        cancel_linked_reminders=cancel_linked_reminders,
    )
    if not ev.eligible:
        return {}, ev

    binding = {
        "action_id": action.id,
        "action_type": action.action_type,
        "target_type": ev.target_type,
        "target_id": ev.target_id,
        "target_title": ev.target_title,
        "operation": ev.compensation_operation,
        "target_revision": ev.target_revision,
        "target_updated_at": _iso_or_none(ev.target_updated_at),
        "linked_revisions": ev.linked_revisions or {},
        "cancel_linked_reminders": bool(cancel_linked_reminders),
        "state_fingerprint": ev.state_fingerprint,
    }
    return binding, ev


def execute_compensating_undo(
    db: Session,
    action_id: str,
    expected_target_updated_at: datetime | str | None = None,
    *,
    expected_target_revision: int | None = None,
    expected_state_fingerprint: str | None = None,
    cancel_linked_reminders: bool = False,
) -> dict[str, Any]:
    """Execute bounded, idempotent compensating undo while preserving full plan/execution history."""
    action = db.scalars(
        select(ActionRecord)
        .where(ActionRecord.id == action_id)
        .execution_options(populate_existing=True)
    ).first()
    if action is None:
        raise NotFoundError("Action", action_id)

    ev = _evaluate_undo(
        db,
        action,
        expected_target_updated_at=expected_target_updated_at,
        expected_target_revision=expected_target_revision,
        expected_state_fingerprint=expected_state_fingerprint,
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
    actual_rev = int(ev.target_revision or getattr(target, "revision", 1) or 1)
    now_ts = datetime.now(UTC)

    if ev.target_type == "task":
        prev_state = {"status": target.status, "title": target.title, "revision": actual_rev}
        upd = db.execute(
            update(TaskItem)
            .where(TaskItem.id == target.id, TaskItem.revision == actual_rev, TaskItem.status == "pending")
            .values(status="cancelled", revision=actual_rev + 1, updated_at=now_ts)
        )
        if upd.rowcount != 1:
            return _record_rejected_cas(db, action, ev, "Task changed concurrently before undo completed.")
        db.expire(target)
        summary = f"Undid task creation: marked task '{target.title}' as cancelled."
    elif ev.target_type == "reminder":
        prev_state = {"status": target.status, "title": target.title, "revision": actual_rev}
        upd = db.execute(
            update(ReminderItem)
            .where(ReminderItem.id == target.id, ReminderItem.revision == actual_rev, ReminderItem.status == "scheduled")
            .values(status="cancelled", revision=actual_rev + 1, updated_at=now_ts)
        )
        if upd.rowcount != 1:
            return _record_rejected_cas(db, action, ev, "Reminder changed concurrently before undo completed.")
        db.expire(target)
        summary = f"Undid reminder creation: marked reminder '{target.title}' as cancelled."
    elif ev.target_type == "calendar_event":
        cancelled_rem_ids: list[str] = []
        if cancel_linked_reminders and ev.linked_reminders:
            for rem in ev.linked_reminders:
                rem_rev = int(getattr(rem, "revision", 1) or 1)
                rem_upd = db.execute(
                    update(ReminderItem)
                    .where(ReminderItem.id == rem.id, ReminderItem.revision == rem_rev, ReminderItem.status == "scheduled")
                    .values(status="cancelled", revision=rem_rev + 1, updated_at=now_ts)
                )
                if rem_upd.rowcount != 1:
                    return _record_rejected_cas(db, action, ev, "Linked reminder changed concurrently before undo completed.")
                db.expire(rem)
                cancelled_rem_ids.append(rem.id)
        prev_state = {
            "status": target.status,
            "title": target.title,
            "revision": actual_rev,
            "cancelled_linked_reminder_ids": cancelled_rem_ids,
        }
        upd = db.execute(
            update(CalendarEvent)
            .where(CalendarEvent.id == target.id, CalendarEvent.revision == actual_rev, CalendarEvent.status == "confirmed")
            .values(status="cancelled", revision=actual_rev + 1, updated_at=now_ts)
        )
        if upd.rowcount != 1:
            return _record_rejected_cas(db, action, ev, "Calendar event changed concurrently before undo completed.")
        db.expire(target)
        summary = f"Undid calendar event creation: marked event '{target.title}' as cancelled."
    elif ev.target_type == "task_completion":
        prev_state = {
            "status": target.status,
            "revision": actual_rev,
            "completed_at": _ensure_utc(target.completed_at).isoformat() if target.completed_at else None,
        }
        upd = db.execute(
            update(TaskItem)
            .where(TaskItem.id == target.id, TaskItem.revision == actual_rev, TaskItem.status == "completed")
            .values(status="pending", completed_at=None, revision=actual_rev + 1, updated_at=now_ts)
        )
        if upd.rowcount != 1:
            return _record_rejected_cas(db, action, ev, "Task changed concurrently before undo completed.")
        db.expire(target)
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


def _record_rejected_cas(
    db: Session,
    action: ActionRecord,
    ev: _UndoEvaluation,
    message: str,
) -> dict[str, Any]:
    rej = CompensatingActionRecord(
        plan_id=action.plan_id,
        action_id=action.id,
        target_type=ev.target_type,
        target_id=ev.target_id,
        previous_state_json=json.dumps({"action_status": action.status}),
        status="rejected",
        summary=message,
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
        "reason_code": "INTERVENING_EDIT",
        "explanation": message,
    }

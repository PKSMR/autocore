from __future__ import annotations

import json
import re
from datetime import datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, StalePlanVersionError, ValidationDomainError
from app.core.security import sanitize_single_line_text
from app.persistence.models import (
    ClarificationRecord,
    Contact,
    Plan,
    PlanRevision,
)
from app.planning.datetime_resolver import (
    apply_meridiem,
    get_zoneinfo,
    normalize_relative_date_expr,
    resolve_datetime,
)
from app.planning.engine import (
    _format_revision_summary,
    _propagate_downstream_dependencies,
    _refresh_action_descriptions,
    recompute_plan_states,
)
from app.policy.engine import invalidate_action_approvals
from app.schemas.actions import ActionStatus, ActionType, compute_params_hash, validate_action_params
from app.schemas.api import (
    ActionResponseItem,
    ClarificationOption,
    ClarificationResponseItem,
    PlanResponse,
)
from app.services.contacts import normalize_phone

_STATUS_LABELS: dict[str, str] = {
    "draft": "Draft",
    "needs_clarification": "Needs clarification",
    "awaiting_approval": "Waiting for your approval",
    "approved": "Approved",
    "ready": "Ready to run",
    "executing": "Running",
    "completed": "Completed",
    "partially_completed": "Partially completed",
    "awaiting_user_action": "Prepared — awaiting your action",
    "failed": "Failed",
    "unknown_outcome": "Uncertain outcome — check before retrying",
    "cancelled": "Cancelled",
    "blocked": "Blocked by dependency",
}


def build_spoken_summary(plan: Plan) -> str:
    """Generate a concise, screen-reader and TTS-friendly summary of the plan."""
    pending_clrs = [c for c in plan.clarifications if c.status == "pending"]
    if pending_clrs:
        return pending_clrs[0].question

    active_actions = [a for a in plan.actions if a.status != ActionStatus.CANCELLED.value]
    if not active_actions:
        return "All pending actions in this plan were cancelled."

    if plan.status == "awaiting_approval":
        titles = ", ".join(a.human_title for a in active_actions[:4])
        return f"I understood {len(active_actions)} action(s): {titles}. Please review and approve to proceed."

    if plan.status in {"completed", "awaiting_user_action", "partially_completed", "failed"}:
        parts = [a.result_summary or f"{a.human_title}: {_STATUS_LABELS.get(a.status, a.status)}" for a in active_actions]
        return " ".join(parts)

    return plan.summary or f"Plan has {len(active_actions)} action(s)."


def serialize_plan(plan: Plan) -> PlanResponse:
    actions_out = [
        ActionResponseItem(
            id=a.id,
            plan_id=a.plan_id,
            plan_version=a.plan_version,
            action_type=a.action_type,
            execution_order=a.execution_order,
            params=json.loads(a.params_json),
            params_hash=a.params_hash,
            depends_on=json.loads(a.depends_on_json or "[]"),
            data_dependencies=json.loads(a.data_dependencies_json or "[]"),
            required_capability=a.required_capability,
            required_permission=a.required_permission,
            requires_confirmation=a.requires_confirmation,
            risk_level=a.risk_level,
            status=a.status,
            status_label=_STATUS_LABELS.get(a.status, a.status),
            idempotency_key=a.idempotency_key,
            execution_attempts=a.execution_attempts,
            external_ref=a.external_ref,
            human_title=a.human_title,
            human_description=a.human_description,
            result_summary=a.result_summary,
            result_payload=json.loads(a.result_payload_json) if a.result_payload_json else None,
            error_code=a.error_code,
            error_message=a.error_message,
            created_at=a.created_at,
            updated_at=a.updated_at,
        )
        for a in sorted(plan.actions, key=lambda x: x.execution_order)
    ]

    clarifications_out = [
        ClarificationResponseItem(
            id=c.id,
            plan_id=c.plan_id,
            plan_version=c.plan_version,
            action_id=c.action_id,
            field_name=c.field_name,
            question=c.question,
            options=[ClarificationOption(**opt) for opt in json.loads(c.options_json or "[]")],
            allowed_format=c.allowed_format,
            status=c.status,
        )
        for c in plan.clarifications
        if c.status == "pending"
    ]

    return PlanResponse(
        id=plan.id,
        session_id=plan.session_id,
        current_version=plan.current_version,
        status=plan.status,
        status_label=_STATUS_LABELS.get(plan.status, plan.status),
        source_transcript=plan.source_transcript,
        interpretation_mode=plan.interpretation_mode,
        summary=plan.summary,
        timezone=plan.timezone,
        actions=actions_out,
        pending_clarifications=clarifications_out,
        spoken_summary=build_spoken_summary(plan),
        created_at=plan.created_at,
        updated_at=plan.updated_at,
    )


def build_active_plan_context(plan: Plan | None) -> dict[str, Any] | None:
    """Return minimal, non-sensitive summary of the active plan for contextual interpretation."""
    if plan is None:
        return None
    editable_statuses = {
        ActionStatus.DRAFT.value,
        ActionStatus.NEEDS_CLARIFICATION.value,
        ActionStatus.AWAITING_APPROVAL.value,
        ActionStatus.APPROVED.value,
        ActionStatus.READY.value,
        ActionStatus.BLOCKED.value,
    }
    editable = [a for a in plan.actions if a.status in editable_statuses]
    compact_actions = []
    for a in plan.actions:
        p = json.loads(a.params_json or "{}")
        entry: dict[str, Any] = {
            "id": a.id,
            "action_type": a.action_type,
            "status": a.status,
            "title": a.human_title,
        }
        rec = p.get("recipient_name") or p.get("recipient_query")
        if rec:
            entry["recipient"] = rec
        if p.get("start_at_utc"):
            entry["start_at_utc"] = p["start_at_utc"]
        if p.get("offset_minutes") is not None:
            entry["offset_minutes"] = p["offset_minutes"]
        compact_actions.append(entry)
    return {
        "plan_id": plan.id,
        "version": plan.current_version,
        "has_editable_actions": len(editable) > 0,
        "source_transcript": plan.source_transcript[:240],
        "actions": compact_actions,
    }


def _plan_reference_utc(plan: Plan, fallback_now_utc: datetime) -> datetime:
    ref = plan.created_at or fallback_now_utc
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    return ref.astimezone(timezone.utc)


def _extract_hm_from_clarification(clr: ClarificationRecord, options: list[dict[str, Any]]) -> tuple[int, int] | None:
    """Extract (hour, minute) hints from clarification options/question (e.g. '8:30 AM (Morning)')."""
    candidates = [str(opt.get("label") or "") for opt in options] + [str(opt.get("value") or "") for opt in options] + [clr.question or ""]
    for text in candidates:
        m = re.search(r"\b(\d{1,2}):(\d{2})\b", text)
        if m:
            h, mn = int(m.group(1)), int(m.group(2))
            if 0 <= h <= 23 and 0 <= mn <= 59:
                return h, mn
    return None


def _extract_fixed_time_from_clarification(
    clr: ClarificationRecord,
    options: list[dict[str, Any]],
    orig_dt,
) -> tuple[int, int] | None:
    hm = _extract_hm_from_clarification(clr, options)
    if hm is not None:
        opt_text = " ".join(str(o.get("label") or "") for o in options)
        if "PM" in opt_text and "AM" not in opt_text:
            return apply_meridiem(hm[0] % 12 or 12, "pm"), hm[1]
        if "AM" in opt_text and "PM" not in opt_text:
            return apply_meridiem(hm[0] % 12 or 12, "am"), hm[1]
    if orig_dt.hour is not None and not orig_dt.time_ambiguous:
        return orig_dt.hour, orig_dt.minute or 0
    return None


def _normalize_clarification_expr(raw_answer: str) -> str:
    cleaned = raw_answer.strip()
    if cleaned == "tomorrow_10am":
        return "tomorrow 10 am"
    if cleaned == "tomorrow_5pm":
        return "tomorrow 5 pm"
    return normalize_relative_date_expr(cleaned)


def resolve_clarification(
    db: Session,
    plan: Plan,
    clarification_id: str,
    expected_plan_version: int,
    selected_option_value: str | None,
    free_text_value: str | None,
    cancel_clarification: bool,
) -> Plan:
    """Resolve or cancel an active clarification deterministically with strict validation."""
    if plan.current_version != expected_plan_version:
        raise StalePlanVersionError(expected_plan_version, plan.current_version)

    clr = next((c for c in plan.clarifications if c.id == clarification_id), None)
    if clr is None:
        raise NotFoundError("Clarification", clarification_id)
    if clr.status != "pending":
        raise ValidationDomainError("This clarification has already been resolved or cancelled.")

    action = next((a for a in plan.actions if a.id == clr.action_id), None)

    if cancel_clarification:
        clr.status = "cancelled"
        clr.resolved_at = datetime.now(timezone.utc)
        if action and action.status == ActionStatus.NEEDS_CLARIFICATION.value:
            action.status = ActionStatus.CANCELLED.value
            invalidate_action_approvals(db, action.id, "Action cancelled during clarification")
        plan.current_version += 1
        for a in plan.actions:
            if a.status not in {ActionStatus.COMPLETED.value, ActionStatus.AWAITING_USER_ACTION.value, ActionStatus.CANCELLED.value}:
                a.plan_version = plan.current_version
                a.idempotency_key = f"{plan.id}:{a.id}:v{plan.current_version}"
                if action is not None:
                    data_deps = set(json.loads(a.data_dependencies_json or "[]"))
                    if action.id in data_deps:
                        invalidate_action_approvals(db, a.id, "Upstream action cancelled during clarification")
        db.add(
            PlanRevision(
                plan_id=plan.id,
                version=plan.current_version,
                source_text="Clarification cancelled",
                interpretation_mode="clarification",
                change_summary=f"Cancelled clarification for '{clr.field_name}'",
            )
        )
        recompute_plan_states(db, plan)
        return plan

    options = json.loads(clr.options_json or "[]")
    valid_option_values = {o["value"] for o in options}
    raw_answer = selected_option_value if selected_option_value is not None else free_text_value
    if not raw_answer or not raw_answer.strip():
        raise ValidationDomainError("Please select an option or enter a value to answer the clarification.")

    if clr.allowed_format == "choice" and valid_option_values:
        candidate = raw_answer.strip().lower() if clr.field_name == "meridiem" else raw_answer
        if candidate not in valid_option_values:
            raise ValidationDomainError("Selected option is not valid for this clarification.")

    if action is None:
        raise NotFoundError("Action", str(clr.action_id))

    params = json.loads(action.params_json)
    tz = get_zoneinfo(plan.timezone)
    now_utc = datetime.now(timezone.utc)

    if clr.field_name == "contact_id":
        contact = db.get(Contact, raw_answer)
        if contact is None:
            raise ValidationDomainError("Selected contact was not found. Please pick a listed contact.")
        params["contact_id"] = contact.id
        params["recipient_name"] = contact.name
        if action.action_type == ActionType.WHATSAPP_PREPARE.value:
            if not contact.phone_e164:
                raise ValidationDomainError(f"Contact '{contact.name}' has no saved phone number.")
            params["phone_e164"] = contact.phone_e164
        else:
            if not contact.email:
                raise ValidationDomainError(f"Contact '{contact.name}' has no saved email address.")
            params["recipient_email"] = contact.email

    elif clr.field_name == "recipient_contact_or_address":
        text_val = sanitize_single_line_text(raw_answer, 254)
        if action.action_type == ActionType.WHATSAPP_PREPARE.value:
            params["phone_e164"] = normalize_phone(text_val)
            if not params.get("recipient_name"):
                params["recipient_name"] = params.get("recipient_query", "Recipient")
        else:
            from app.schemas.api import validate_email_field
            try:
                params["recipient_email"] = validate_email_field(text_val)
                if not params.get("recipient_name"):
                    params["recipient_name"] = params.get("recipient_query", "Recipient")
            except ValueError as exc:
                raise ValidationDomainError("Please enter a valid email address.") from exc

    elif clr.field_name == "meridiem":
        mer = raw_answer.strip().lower()
        if mer not in {"am", "pm"}:
            raise ValidationDomainError("Please choose either 'am' or 'pm'.")
        dt_field = "remind_at_utc" if action.action_type == ActionType.REMINDER_CREATE.value else "start_at_utc"
        existing_start = params.get(dt_field)
        if existing_start:
            dt_existing = datetime.fromisoformat(str(existing_start))
            if dt_existing.tzinfo is None:
                dt_existing = dt_existing.replace(tzinfo=timezone.utc)
            local_dt = dt_existing.astimezone(tz)
            h12 = local_dt.hour % 12 or 12
            new_h = apply_meridiem(h12, mer)
            new_utc = datetime.combine(
                local_dt.date(),
                time(hour=new_h, minute=local_dt.minute),
                tzinfo=tz,
            ).astimezone(timezone.utc)
            params[dt_field] = new_utc.isoformat()
            if action.action_type == ActionType.CALENDAR_CREATE_EVENT.value:
                params["end_at_utc"] = (new_utc + timedelta(minutes=int(params.get("duration_minutes") or 60))).isoformat()
                params["date_missing"] = False
            params["time_ambiguous"] = False
        else:
            ref_utc = _plan_reference_utc(plan, now_utc)
            dt_res = resolve_datetime(plan.source_transcript, ref_utc, plan.timezone, fallback_meridiem=mer)
            hour_24: int | None = None
            minute_val: int = 0
            if dt_res.hour is not None and dt_res.minute is not None:
                hour_24 = dt_res.hour
                minute_val = dt_res.minute
            else:
                hm = _extract_hm_from_clarification(clr, options)
                if hm is not None:
                    h_raw, minute_val = hm
                    h12 = h_raw % 12 or 12
                    hour_24 = apply_meridiem(h12, mer)

            if hour_24 is None:
                raise ValidationDomainError(
                    "Could not determine the hour to apply AM/PM to. Please edit the action time directly."
                )

            if dt_res.date_resolved is not None:
                new_utc = datetime.combine(
                    dt_res.date_resolved,
                    time(hour=hour_24, minute=minute_val),
                    tzinfo=tz,
                ).astimezone(timezone.utc)
                params[dt_field] = new_utc.isoformat()
                if action.action_type == ActionType.CALENDAR_CREATE_EVENT.value:
                    params["end_at_utc"] = (
                        new_utc + timedelta(minutes=int(params.get("duration_minutes") or 60))
                    ).isoformat()
                    params["date_missing"] = False
                params["time_ambiguous"] = False
            else:
                # Date was omitted in the original instruction: keep time_ambiguous=False and ask for the date explicitly
                h12_disp = hour_24 % 12 or 12
                t_label = f"{h12_disp}:{minute_val:02d} {mer.upper()}"
                follow_up_field = (
                    "reminder_offset_or_time"
                    if action.action_type == ActionType.REMINDER_CREATE.value
                    else "start_at_utc"
                )
                params["time_ambiguous"] = False
                if action.action_type == ActionType.CALENDAR_CREATE_EVENT.value:
                    params["date_missing"] = True
                plan.clarifications.append(
                    ClarificationRecord(
                        plan_id=plan.id,
                        plan_version=plan.current_version + 1,
                        action_id=action.id,
                        field_name=follow_up_field,
                        question=f"What date should '{params.get('title', 'this action')}' at {t_label} be scheduled for?",
                        options_json=json.dumps([
                            {"value": f"today {t_label.lower()}", "label": f"Today at {t_label}"},
                            {"value": f"tomorrow {t_label.lower()}", "label": f"Tomorrow at {t_label}"},
                        ]),
                        allowed_format="choice_or_text",
                        status="pending",
                    )
                )

    elif clr.field_name == "start_at_utc":
        expr = _normalize_clarification_expr(raw_answer)
        # Support exact ISO-8601 timestamp choices (e.g. DST fold disambiguation)
        if "T" in expr and ("+" in expr or expr.endswith("Z")):
            try:
                iso_dt = datetime.fromisoformat(expr.replace("Z", "+00:00"))
                if iso_dt.tzinfo is None:
                    iso_dt = iso_dt.replace(tzinfo=tz)
                chosen_utc = iso_dt.astimezone(timezone.utc)
            except ValueError as exc:
                raise ValidationDomainError("Invalid timestamp option.") from exc
        else:
            ref_utc = _plan_reference_utc(plan, now_utc)
            orig_dt = resolve_datetime(plan.source_transcript, ref_utc, plan.timezone)
            fallback_hm = _extract_fixed_time_from_clarification(clr, options, orig_dt)

            dt_res = resolve_datetime(
                expr,
                ref_utc,
                plan.timezone,
                fallback_date=orig_dt.date_resolved,
                fallback_time=fallback_hm,
            )
            if dt_res.date_invalid or dt_res.time_invalid:
                raise ValidationDomainError(dt_res.invalid_reason or "Invalid date or time provided.")
            if not dt_res.start_at_utc or dt_res.time_ambiguous or dt_res.kal_ambiguous or dt_res.dst_nonexistent:
                raise ValidationDomainError(
                    dt_res.ambiguity_note or "Please provide a clear date and time (e.g., 'tomorrow 10 AM')."
                )
            chosen_utc = dt_res.start_at_utc
        params["start_at_utc"] = chosen_utc.isoformat()
        params["end_at_utc"] = (
            chosen_utc + timedelta(minutes=int(params.get("duration_minutes") or 60))
        ).isoformat()
        params["date_missing"] = False
        params["time_ambiguous"] = False
        params["ambiguity_note"] = None

    elif clr.field_name == "reminder_offset_or_time":
        raw_clean = raw_answer.strip()
        if raw_clean.isdigit() and params.get("source_action_ref"):
            offset = int(raw_clean)
            if offset < 0 or offset > 10080:
                raise ValidationDomainError("Reminder offset must be between 0 and 10080 minutes.")
            params["offset_minutes"] = offset
            src_act = next((x for x in plan.actions if x.id == params["source_action_ref"]), None)
            if src_act:
                src_p = json.loads(src_act.params_json)
                if src_p.get("start_at_utc"):
                    src_dt = datetime.fromisoformat(str(src_p["start_at_utc"]))
                    params["remind_at_utc"] = (src_dt - timedelta(minutes=offset)).isoformat()
            params["time_ambiguous"] = False
        else:
            ref_utc = _plan_reference_utc(plan, now_utc)
            orig_dt = resolve_datetime(plan.source_transcript, ref_utc, plan.timezone)
            fallback_hm = _extract_fixed_time_from_clarification(clr, options, orig_dt)
            expr = _normalize_clarification_expr(raw_clean)
            dt_res = resolve_datetime(
                expr,
                ref_utc,
                plan.timezone,
                fallback_date=orig_dt.date_resolved,
                fallback_time=fallback_hm,
            )
            if dt_res.date_invalid or dt_res.time_invalid:
                raise ValidationDomainError(dt_res.invalid_reason or "Invalid date or time provided.")
            if not dt_res.start_at_utc or dt_res.time_ambiguous or dt_res.kal_ambiguous or dt_res.dst_nonexistent:
                raise ValidationDomainError(
                    dt_res.ambiguity_note or "Please provide an offset in minutes (e.g. 30) or a clear date and time."
                )
            params["remind_at_utc"] = dt_res.start_at_utc.isoformat()
            params["time_ambiguous"] = False

    elif clr.field_name == "intent_confirmation":
        choice = raw_answer.strip().lower()
        if choice in {"cancel", "no", "abort", "skip"}:
            plan.current_version += 1
            clr.status = "resolved"
            clr.resolved_value_json = json.dumps(raw_answer)
            clr.resolved_at = now_utc
            action.status = ActionStatus.CANCELLED.value
            action.plan_version = plan.current_version
            invalidate_action_approvals(db, action.id, "User declined uncertain action")
            for a in plan.actions:
                if a.id != action.id and a.status not in {
                    ActionStatus.COMPLETED.value,
                    ActionStatus.AWAITING_USER_ACTION.value,
                    ActionStatus.CANCELLED.value,
                }:
                    a.plan_version = plan.current_version
                    a.idempotency_key = f"{plan.id}:{a.id}:v{plan.current_version}"
                    if action.id in set(json.loads(a.data_dependencies_json or "[]")):
                        invalidate_action_approvals(db, a.id, "Upstream uncertain action declined")
            db.add(
                PlanRevision(
                    plan_id=plan.id,
                    version=plan.current_version,
                    source_text=f"Clarification declined ({clr.field_name})",
                    interpretation_mode="clarification",
                    change_summary=f"Cancelled uncertain action '{action.human_title}'",
                )
            )
            db.flush()
            recompute_plan_states(db, plan)
            db.flush()
            return plan
        if choice not in {"proceed", "yes", "confirm", "ok"}:
            raise ValidationDomainError("Please choose whether to proceed or cancel this action.")
        if action.action_type == ActionType.CALENDAR_CREATE_EVENT.value:
            params["ambiguity_note"] = None

    validated = validate_action_params(action.action_type, params)
    dumped = validated.model_dump(mode="json")
    dumped.pop("action_type", None)

    plan.current_version += 1
    clr.status = "resolved"
    clr.resolved_value_json = json.dumps(raw_answer)
    clr.resolved_at = now_utc

    action.plan_version = plan.current_version
    action.params_json = json.dumps(dumped, sort_keys=True)
    action.params_hash = compute_params_hash(action.action_type, dumped)
    action.idempotency_key = f"{plan.id}:{action.id}:v{plan.current_version}"
    _refresh_action_descriptions(action, dumped, plan.timezone)
    invalidate_action_approvals(db, action.id, "Resolved clarification")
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
            source_text=f"Clarification resolved ({clr.field_name})",
            interpretation_mode="clarification",
            change_summary=_format_revision_summary(f"Resolved clarification for '{clr.field_name}'", plan),
        )
    )
    db.flush()
    return plan


def remove_pending_action(db: Session, plan: Plan, action_id: str, expected_plan_version: int) -> Plan:
    if plan.current_version != expected_plan_version:
        raise StalePlanVersionError(expected_plan_version, plan.current_version)
    action = next((a for a in plan.actions if a.id == action_id), None)
    if action is None:
        raise NotFoundError("Action", action_id)
    if action.status in {
        ActionStatus.COMPLETED.value,
        ActionStatus.AWAITING_USER_ACTION.value,
        ActionStatus.EXECUTING.value,
        ActionStatus.UNKNOWN_OUTCOME.value,
    }:
        raise ValidationDomainError("Already executed or uncertain actions cannot be removed.")

    plan.current_version += 1
    action.status = ActionStatus.CANCELLED.value
    action.plan_version = plan.current_version
    invalidate_action_approvals(db, action.id, "Removed by user")
    for clr in plan.clarifications:
        if clr.action_id == action.id and clr.status == "pending":
            clr.status = "cancelled"

    for a in plan.actions:
        if a.id != action.id and a.status not in {
            ActionStatus.COMPLETED.value,
            ActionStatus.AWAITING_USER_ACTION.value,
            ActionStatus.CANCELLED.value,
        }:
            a.plan_version = plan.current_version
            a.idempotency_key = f"{plan.id}:{a.id}:v{plan.current_version}"
            data_deps = set(json.loads(a.data_dependencies_json or "[]"))
            if action.id in data_deps:
                invalidate_action_approvals(db, a.id, "Upstream source action cancelled")

    recompute_plan_states(db, plan)
    db.add(
        PlanRevision(
            plan_id=plan.id,
            version=plan.current_version,
            source_text=f"Removed action {action.human_title}",
            interpretation_mode="manual_edit",
            change_summary=_format_revision_summary(f"Cancelled '{action.human_title}'", plan),
        )
    )
    db.flush()
    return plan

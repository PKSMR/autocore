from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.registry import get_connector_registry
from app.persistence.models import ActionRecord, ApprovalRecord, ClarificationRecord
from app.schemas.actions import ActionStatus, ActionType, validate_action_params


@dataclass(slots=True)
class PolicyEvaluation:
    status: ActionStatus
    missing_fields: list[str]
    blocked_reason: str | None = None
    approved: bool = False


def has_valid_approval(db: Session, action: ActionRecord) -> bool:
    approval = db.scalars(
        select(ApprovalRecord).where(
            ApprovalRecord.plan_id == action.plan_id,
            ApprovalRecord.action_id == action.id,
            ApprovalRecord.plan_version == action.plan_version,
            ApprovalRecord.params_hash == action.params_hash,
            ApprovalRecord.decision == "approved",
            ApprovalRecord.is_valid.is_(True),
        )
    ).first()
    return approval is not None


def invalidate_action_approvals(db: Session, action_id: str, reason: str) -> int:
    approvals = list(
        db.scalars(
            select(ApprovalRecord).where(
                ApprovalRecord.action_id == action_id,
                ApprovalRecord.is_valid.is_(True),
            )
        ).all()
    )
    for apr in approvals:
        apr.is_valid = False
        apr.invalidated_reason = reason
    if approvals:
        db.flush()
    return len(approvals)


def evaluate_action_policy(
    db: Session,
    action: ActionRecord,
    all_actions_by_id: dict[str, ActionRecord],
) -> PolicyEvaluation:
    """Deterministic policy gate deciding action readiness without trusting LLM state."""
    terminal_or_active = {
        ActionStatus.COMPLETED.value,
        ActionStatus.AWAITING_USER_ACTION.value,
        ActionStatus.CANCELLED.value,
        ActionStatus.EXECUTING.value,
        ActionStatus.UNKNOWN_OUTCOME.value,
        ActionStatus.FAILED.value,
    }
    if action.status in terminal_or_active:
        return PolicyEvaluation(status=ActionStatus(action.status), missing_fields=[])

    registry = get_connector_registry()
    connector = registry.get_for_action_type(action.action_type)
    if connector is None:
        return PolicyEvaluation(
            status=ActionStatus.FAILED,
            missing_fields=[],
            blocked_reason=f"Unsupported action type: {action.action_type}",
        )

    avail, detail = connector.is_available()
    if not avail:
        return PolicyEvaluation(
            status=ActionStatus.BLOCKED,
            missing_fields=[],
            blocked_reason=f"Connector unavailable: {detail}",
        )

    # Validate strict parameter schema
    raw_params: dict[str, Any] = json.loads(action.params_json)
    validate_action_params(action.action_type, raw_params)

    # Check unresolved clarifications or missing fields
    pending_clarifications = list(
        db.scalars(
            select(ClarificationRecord).where(
                ClarificationRecord.action_id == action.id,
                ClarificationRecord.status == "pending",
            )
        ).all()
    )
    missing_fields = [c.field_name for c in pending_clarifications]

    if action.action_type == ActionType.CALENDAR_CREATE_EVENT.value:
        if not raw_params.get("start_at_utc") or raw_params.get("date_missing") or raw_params.get("time_ambiguous"):
            if "start_at_utc" not in missing_fields:
                missing_fields.append("start_at_utc")
    elif action.action_type == ActionType.CALENDAR_RESCHEDULE.value:
        if not raw_params.get("new_start_at_utc"):
            if "new_start_at_utc" not in missing_fields:
                missing_fields.append("new_start_at_utc")
    elif action.action_type == ActionType.REMINDER_CREATE.value:
        if (not raw_params.get("remind_at_utc") and raw_params.get("offset_minutes") is None) or raw_params.get("time_ambiguous"):
            if "remind_at_utc" not in missing_fields:
                missing_fields.append("remind_at_utc")
    elif action.action_type == ActionType.REMINDER_RESCHEDULE.value:
        if not raw_params.get("new_remind_at_utc") and raw_params.get("offset_minutes") is None:
            if "new_remind_at_utc" not in missing_fields:
                missing_fields.append("new_remind_at_utc")
    elif action.action_type == ActionType.WHATSAPP_PREPARE.value:
        if not raw_params.get("phone_e164"):
            if "recipient" not in missing_fields:
                missing_fields.append("recipient")
    elif action.action_type == ActionType.EMAIL_DRAFT.value:
        if not raw_params.get("recipient_email"):
            if "recipient" not in missing_fields:
                missing_fields.append("recipient")

    if missing_fields:
        return PolicyEvaluation(status=ActionStatus.NEEDS_CLARIFICATION, missing_fields=missing_fields)

    # Check execution dependencies
    dep_ids: list[str] = json.loads(action.depends_on_json or "[]")
    for dep_id in dep_ids:
        dep = all_actions_by_id.get(dep_id)
        if dep is None:
            return PolicyEvaluation(
                status=ActionStatus.BLOCKED,
                missing_fields=[],
                blocked_reason=f"Missing prerequisite action '{dep_id}'.",
            )
        if dep.status in {
            ActionStatus.FAILED.value,
            ActionStatus.CANCELLED.value,
            ActionStatus.BLOCKED.value,
            ActionStatus.UNKNOWN_OUTCOME.value,
        }:
            return PolicyEvaluation(
                status=ActionStatus.BLOCKED,
                missing_fields=[],
                blocked_reason=f"Blocked because prerequisite '{dep.human_title}' did not complete ({dep.status}).",
            )

    approved = has_valid_approval(db, action)
    if action.requires_confirmation and not approved:
        return PolicyEvaluation(status=ActionStatus.AWAITING_APPROVAL, missing_fields=[], approved=False)

    return PolicyEvaluation(status=ActionStatus.READY, missing_fields=[], approved=True)

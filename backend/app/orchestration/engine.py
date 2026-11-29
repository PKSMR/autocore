from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session, SessionTransactionOrigin

from app.connectors.base import ConnectorExecutionResult
from app.connectors.registry import get_connector_registry
from app.core.config import get_settings
from app.core.errors import NotFoundError, StalePlanVersionError, ValidationDomainError
from app.persistence.models import ActionRecord, ApprovalRecord, ExecutionAttempt, Plan
from app.planning.engine import recompute_plan_states
from app.policy.engine import evaluate_action_policy, has_valid_approval
from app.schemas.actions import ActionStatus, ActionType, ErrorClassification

_NON_APPROVABLE_ACTION_STATUSES = {
    ActionStatus.COMPLETED.value,
    ActionStatus.AWAITING_USER_ACTION.value,
    ActionStatus.CANCELLED.value,
    ActionStatus.EXECUTING.value,
    ActionStatus.UNKNOWN_OUTCOME.value,
    ActionStatus.FAILED.value,
    ActionStatus.BLOCKED.value,
}


def _prepare_sqlite_write_tx(db: Session) -> bool:
    """Acquire BEGIN IMMEDIATE on SQLite when safe, returning True if a stale read snapshot was closed."""
    if db.get_bind().dialect.name != "sqlite":
        return False
    if not db.in_transaction():
        db.execute(text("BEGIN IMMEDIATE"))
        return False
    trans = db.get_transaction()
    has_pending_changes = bool(db.new or db.dirty or db.deleted)
    if (
        trans is not None
        and trans.origin == SessionTransactionOrigin.AUTOBEGIN
        and not has_pending_changes
        and not db.in_nested_transaction()
    ):
        db.commit()
        db.execute(text("BEGIN IMMEDIATE"))
        return True
    return False


def record_plan_approvals(
    db: Session,
    plan: Plan,
    expected_plan_version: int,
    action_ids: list[str] | None,
    decision: str,
    approved_via: str,
) -> Plan:
    """Bind user approval or rejection to exact (plan_version, params_hash)."""
    if plan.current_version != expected_plan_version:
        raise StalePlanVersionError(expected_plan_version, plan.current_version)

    target_set = set(action_ids) if action_ids is not None else None
    actions_by_id = {a.id: a for a in plan.actions}

    acted = 0
    for action in sorted(plan.actions, key=lambda x: x.execution_order):
        if target_set is not None and action.id not in target_set:
            continue
        if action.status in _NON_APPROVABLE_ACTION_STATUSES:
            continue

        ev = evaluate_action_policy(db, action, actions_by_id)
        if decision == "approved" and ev.status == ActionStatus.NEEDS_CLARIFICATION:
            raise ValidationDomainError(
                f"Cannot approve '{action.human_title}' until clarification is resolved.",
                details={"action_id": action.id, "missing_fields": ev.missing_fields},
            )
        if decision == "approved" and ev.status in {ActionStatus.BLOCKED, ActionStatus.FAILED}:
            raise ValidationDomainError(
                ev.blocked_reason or f"Cannot approve '{action.human_title}' while its status is '{ev.status.value}'.",
                details={"action_id": action.id, "status": ev.status.value},
            )

        # Invalidate prior approvals for this action before recording new decision
        prior = list(
            db.scalars(
                select(ApprovalRecord).where(
                    ApprovalRecord.action_id == action.id,
                    ApprovalRecord.is_valid.is_(True),
                )
            ).all()
        )
        for p in prior:
            p.is_valid = False
            p.invalidated_reason = f"Superseded by {decision}"

        db.add(
            ApprovalRecord(
                plan_id=plan.id,
                action_id=action.id,
                plan_version=plan.current_version,
                params_hash=action.params_hash,
                decision=decision,
                approved_via=approved_via,
                is_valid=True,
            )
        )
        if decision == "rejected":
            action.status = ActionStatus.CANCELLED.value
            for other in plan.actions:
                if other.id != action.id and other.status not in {
                    ActionStatus.COMPLETED.value,
                    ActionStatus.AWAITING_USER_ACTION.value,
                    ActionStatus.CANCELLED.value,
                }:
                    data_deps = set(json.loads(other.data_dependencies_json or "[]"))
                    if action.id in data_deps:
                        prior_dep = list(
                            db.scalars(
                                select(ApprovalRecord).where(
                                    ApprovalRecord.action_id == other.id,
                                    ApprovalRecord.is_valid.is_(True),
                                )
                            ).all()
                        )
                        for p_dep in prior_dep:
                            p_dep.is_valid = False
                            p_dep.invalidated_reason = "Upstream source action rejected"
        else:
            action.status = ActionStatus.READY.value
        acted += 1

    if acted == 0:
        raise ValidationDomainError("No eligible pending actions matched your approval request.")

    db.flush()
    recompute_plan_states(db, plan)
    db.flush()
    return plan


def execute_plan(
    db: Session,
    plan: Plan,
    expected_plan_version: int,
    action_ids: list[str] | None = None,
) -> Plan:
    """Execute approved actions in topological dependency order with 2-phase crash-safe commits."""
    if plan.current_version != expected_plan_version:
        raise StalePlanVersionError(expected_plan_version, plan.current_version)

    target_set = set(action_ids) if action_ids is not None else None
    registry = get_connector_registry()
    settings = get_settings()

    if _prepare_sqlite_write_tx(db):
        db.refresh(plan)
        for a in plan.actions:
            db.refresh(a)

    actions_ordered = sorted(plan.actions, key=lambda x: x.execution_order)
    actions_by_id = {a.id: a for a in actions_ordered}
    resolved_payloads: dict[str, dict[str, Any]] = {}

    # Seed payloads from already-completed actions in this plan
    for act in actions_ordered:
        if act.status in {ActionStatus.COMPLETED.value, ActionStatus.AWAITING_USER_ACTION.value} and act.result_payload_json:
            resolved_payloads[act.id] = json.loads(act.result_payload_json)

    for action in actions_ordered:
        if target_set is not None and action.id not in target_set:
            continue

        if not db.in_transaction():
            _prepare_sqlite_write_tx(db)
            db.refresh(action)

        # Invariant 8: Never repeat already succeeded actions
        if action.status in {ActionStatus.COMPLETED.value, ActionStatus.AWAITING_USER_ACTION.value}:
            continue
        if action.status == ActionStatus.CANCELLED.value:
            continue
        # Invariant 9/10: Never blindly retry unknown_outcome or contend with active worker
        if action.status in {ActionStatus.UNKNOWN_OUTCOME.value, ActionStatus.EXECUTING.value}:
            continue

        # Re-evaluate policy right before execution
        ev = evaluate_action_policy(db, action, actions_by_id)
        if ev.status == ActionStatus.NEEDS_CLARIFICATION:
            action.status = ActionStatus.NEEDS_CLARIFICATION.value
            continue
        if ev.status == ActionStatus.AWAITING_APPROVAL:
            action.status = ActionStatus.AWAITING_APPROVAL.value
            continue
        if ev.status == ActionStatus.BLOCKED:
            action.status = ActionStatus.BLOCKED.value
            action.error_message = ev.blocked_reason
            continue

        # Verify dependencies succeeded
        dep_ids: list[str] = json.loads(action.depends_on_json or "[]")
        dep_failed = [
            actions_by_id[d]
            for d in dep_ids
            if d in actions_by_id and actions_by_id[d].status not in {ActionStatus.COMPLETED.value, ActionStatus.AWAITING_USER_ACTION.value}
        ]
        if dep_failed:
            action.status = ActionStatus.BLOCKED.value
            action.error_code = "DEPENDENCY_NOT_COMPLETED"
            action.error_message = f"Blocked because '{dep_failed[0].human_title}' did not complete."
            continue

        if action.requires_confirmation and not has_valid_approval(db, action):
            action.status = ActionStatus.AWAITING_APPROVAL.value
            continue

        if action.status != ActionStatus.READY.value:
            action.status = ActionStatus.READY.value
        db.flush()

        # Atomic DB execution claim to prevent duplicate concurrent execution
        claim_stmt = (
            update(ActionRecord)
            .where(
                ActionRecord.id == action.id,
                ActionRecord.plan_version == expected_plan_version,
                ActionRecord.execution_claimed.is_(False),
                ActionRecord.status.in_([ActionStatus.READY.value, ActionStatus.APPROVED.value]),
            )
            .values(execution_claimed=True, status=ActionStatus.EXECUTING.value)
        )
        claim_res = db.execute(claim_stmt)
        db.flush()
        if claim_res.rowcount != 1:
            # Another worker claimed or completed this action
            db.refresh(action)
            continue

        db.refresh(action)
        connector = registry.get_for_action_type(action.action_type)
        if connector is None:
            action.status = ActionStatus.FAILED.value
            action.error_code = "UNSUPPORTED_ACTION"
            action.error_message = f"No registered connector for '{action.action_type}'."
            action.execution_claimed = False
            recompute_plan_states(db, plan)
            db.commit()
            continue

        params = json.loads(action.params_json)
        dep_payloads = {d: resolved_payloads[d] for d in dep_ids if d in resolved_payloads}

        max_attempts = 1 + settings.max_retry_attempts
        final_result: ConnectorExecutionResult | None = None

        for _ in range(max_attempts):
            if not db.in_transaction():
                _prepare_sqlite_write_tx(db)
                db.refresh(action)

            action.execution_attempts += 1
            attempt = ExecutionAttempt(
                action_id=action.id,
                plan_version=action.plan_version,
                attempt_number=action.execution_attempts,
                idempotency_key=action.idempotency_key,
                status="executing",
            )
            db.add(attempt)
            db.flush()
            attempt_id = attempt.id

            # Phase 1: Durable commit of EXECUTING claim & ExecutionAttempt(status='executing')
            # BEFORE invoking connector.execute() so mid-execution crashes remain visible on restart.
            db.commit()
            db.refresh(action)

            # Phase 2a: Execute connector inside SAVEPOINT so partial connector writes roll back on error.
            _prepare_sqlite_write_tx(db)
            try:
                with db.begin_nested():
                    res = connector.execute(db, action.id, plan.id, params, dep_payloads)
            except TimeoutError:
                res = ConnectorExecutionResult(
                    final_status=ActionStatus.UNKNOWN_OUTCOME,
                    summary="Connector timed out; outcome is uncertain. Please verify before retrying.",
                    error_code="TIMEOUT_UNKNOWN_OUTCOME",
                    error_message="Connector call timed out; external side effect may or may not have occurred.",
                    error_classification=ErrorClassification.UNKNOWN_OUTCOME,
                    retryable=False,
                )
            except Exception as exc:
                res = ConnectorExecutionResult(
                    final_status=ActionStatus.FAILED,
                    summary="Connector execution failed unexpectedly.",
                    error_code="CONNECTOR_EXCEPTION",
                    error_message=str(exc)[:300],
                    error_classification=ErrorClassification.PERMANENT,
                    retryable=False,
                )

            # Phase 2b: Finalize attempt outcome
            attempt_row = db.get(ExecutionAttempt, attempt_id)
            assert attempt_row is not None
            attempt_row.status = res.final_status.value
            attempt_row.error_classification = res.error_classification.value if res.error_classification else None
            attempt_row.external_ref = res.external_ref
            attempt_row.outcome_payload_json = json.dumps(res.payload) if res.payload else None
            attempt_row.error_message = res.error_message
            attempt_row.finished_at = datetime.now(timezone.utc)

            final_result = res
            if res.final_status in {ActionStatus.COMPLETED, ActionStatus.AWAITING_USER_ACTION, ActionStatus.UNKNOWN_OUTCOME}:
                break
            if not res.retryable or res.error_classification != ErrorClassification.TRANSIENT:
                break
            db.commit()
            db.refresh(action)

        assert final_result is not None
        action.status = final_result.final_status.value
        action.external_ref = final_result.external_ref
        action.result_summary = final_result.summary
        action.result_payload_json = json.dumps(final_result.payload) if final_result.payload else None
        action.error_code = final_result.error_code
        action.error_message = final_result.error_message
        action.execution_claimed = False

        if final_result.final_status in {ActionStatus.COMPLETED, ActionStatus.AWAITING_USER_ACTION} and final_result.payload:
            resolved_payloads[action.id] = final_result.payload
        if (
            final_result.final_status == ActionStatus.COMPLETED
            and final_result.external_ref
            and action.action_type in {
                ActionType.TASK_COMPLETE.value,
                ActionType.TASK_REOPEN.value,
                ActionType.TASK_RENAME.value,
                ActionType.CALENDAR_RESCHEDULE.value,
                ActionType.REMINDER_RESCHEDULE.value,
                ActionType.REMINDER_CANCEL.value,
            }
        ):
            from app.services.confirmations import invalidate_undo_proposals_for_target

            invalidate_undo_proposals_for_target(db, final_result.external_ref)

        recompute_plan_states(db, plan)
        db.commit()

    recompute_plan_states(db, plan)
    if db.in_transaction():
        db.commit()
    return plan


def retry_failed_action(db: Session, plan: Plan, action_id: str, expected_plan_version: int) -> Plan:
    """Safely retry a failed action (never blindly retries unknown_outcome or already-completed actions)."""
    if plan.current_version != expected_plan_version:
        raise StalePlanVersionError(expected_plan_version, plan.current_version)

    action = next((a for a in plan.actions if a.id == action_id), None)
    if action is None:
        raise NotFoundError("Action", action_id)

    if action.status in {ActionStatus.COMPLETED.value, ActionStatus.AWAITING_USER_ACTION.value}:
        raise ValidationDomainError("This action already succeeded and will not be repeated.")
    if action.status == ActionStatus.UNKNOWN_OUTCOME.value:
        raise ValidationDomainError(
            "This action timed out with an uncertain external outcome. Reconcile or inspect the external target before retrying."
        )
    if action.status != ActionStatus.FAILED.value:
        raise ValidationDomainError(f"Only failed actions can be retried (current status: {action.status}).")

    action.status = ActionStatus.READY.value
    action.error_code = None
    action.error_message = None
    db.flush()
    return execute_plan(db, plan, expected_plan_version, action_ids=[action.id])


def reconcile_interrupted_executions(db: Session) -> int:
    """On startup, transition any wedged 'executing' actions from an unclean crash to 'unknown_outcome'."""
    wedged = list(
        db.scalars(
            select(ActionRecord).where(
                (ActionRecord.status == ActionStatus.EXECUTING.value) | (ActionRecord.execution_claimed.is_(True))
            )
        ).all()
    )
    affected_plans: set[str] = set()
    for act in wedged:
        act.execution_claimed = False
        if act.status == ActionStatus.EXECUTING.value:
            act.status = ActionStatus.UNKNOWN_OUTCOME.value
            act.error_code = "INTERRUPTED_UNKNOWN_OUTCOME"
            act.error_message = (
                "Execution was interrupted by an application restart; "
                "inspect persisted records before retrying."
            )
        affected_plans.add(act.plan_id)

    for pid in affected_plans:
        plan = db.get(Plan, pid)
        if plan is not None:
            recompute_plan_states(db, plan)
    if wedged:
        db.flush()
    return len(wedged)

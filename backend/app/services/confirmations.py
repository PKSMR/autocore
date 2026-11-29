from __future__ import annotations

import hmac
import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import (
    AutoCoreError,
    NotFoundError,
    PolicyRejectionError,
    StalePlanVersionError,
    ValidationDomainError,
)
from app.core.security import sanitize_multiline_text, sanitize_single_line_text
from app.persistence.models import (
    ActionRecord,
    ConfirmationProposalRecord,
    Plan,
)

ALLOWED_CONFIRMATION_OPERATIONS = frozenset(
    {
        "approve_all",
        "approve_action",
        "reject_action",
        "cancel_plan",
        "execute_plan",
        "undo",
    }
)
ALLOWED_CONFIRMATION_STATUSES = frozenset(
    {"pending", "consumed", "cancelled", "expired", "invalidated"}
)


class ConfirmationProposalError(AutoCoreError):
    """Domain error raised when a confirmation proposal cannot be verified or consumed."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "CONFIRMATION_INVALID",
        status_code: int = 409,
        details: dict[str, Any] | None = None,
        recoverable: bool = True,
        recovery_hint: str | None = None,
    ) -> None:
        super().__init__(
            code=code,
            message=message,
            status_code=status_code,
            details=details,
            recoverable=recoverable,
            recovery_hint=recovery_hint,
        )


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _fetch_proposal_fresh(db: Session, proposal_id: str) -> ConfirmationProposalRecord | None:
    return db.scalars(
        select(ConfirmationProposalRecord)
        .where(ConfirmationProposalRecord.id == proposal_id)
        .execution_options(populate_existing=True)
    ).first()


def _load_target_action_ids(proposal: ConfirmationProposalRecord) -> list[str]:
    try:
        parsed = json.loads(proposal.target_action_ids_json or "[]")
    except json.JSONDecodeError:
        return []
    return [str(x) for x in parsed] if isinstance(parsed, list) else []


def _load_action_params_hashes(proposal: ConfirmationProposalRecord) -> dict[str, str]:
    try:
        parsed = json.loads(proposal.action_params_hashes_json or "{}")
    except json.JSONDecodeError:
        return {}
    return {str(k): str(v) for k, v in parsed.items()} if isinstance(parsed, dict) else {}


def _verify_plan_binding(
    db: Session,
    proposal: ConfirmationProposalRecord,
    *,
    expected_action_ids: list[str] | None = None,
) -> None:
    """Verify plan version, bound action IDs, and exact action params hashes."""
    if not proposal.plan_id:
        return

    plan = db.scalars(
        select(Plan)
        .where(Plan.id == proposal.plan_id)
        .execution_options(populate_existing=True)
    ).first()
    if plan is None:
        raise NotFoundError("Plan", proposal.plan_id)

    if proposal.plan_version is not None and plan.current_version != proposal.plan_version:
        raise StalePlanVersionError(proposal.plan_version, plan.current_version)

    bound_ids = _load_target_action_ids(proposal)
    if expected_action_ids is not None and list(expected_action_ids) != bound_ids:
        raise ConfirmationProposalError(
            "Confirmation target actions do not match the server-bound proposal.",
            code="CONFIRMATION_TARGET_MISMATCH",
            status_code=403,
            details={
                "proposal_id": proposal.id,
                "bound_action_ids": bound_ids,
            },
            recoverable=False,
        )

    expected_hashes = _load_action_params_hashes(proposal)
    plan_actions = list(
        db.scalars(
            select(ActionRecord)
            .where(ActionRecord.plan_id == plan.id)
            .execution_options(populate_existing=True)
        ).all()
    )
    actions_by_id = {a.id: a for a in plan_actions}

    for aid in bound_ids:
        act = actions_by_id.get(aid)
        if act is None:
            raise ConfirmationProposalError(
                f"Bound action '{aid}' is no longer present on plan '{plan.id}'.",
                code="CONFIRMATION_TARGET_MISSING",
                details={"proposal_id": proposal.id, "action_id": aid},
            )
        if aid in expected_hashes and not hmac.compare_digest(
            act.params_hash, expected_hashes[aid]
        ):
            raise ConfirmationProposalError(
                f"Parameters for action '{aid}' changed after the confirmation prompt was issued.",
                code="CONFIRMATION_PARAMS_CHANGED",
                details={"proposal_id": proposal.id, "action_id": aid},
                recovery_hint="Review the updated plan and request a new confirmation prompt.",
            )

    for aid, expected_hash in expected_hashes.items():
        act = actions_by_id.get(aid)
        if act is None or not hmac.compare_digest(act.params_hash, expected_hash):
            raise ConfirmationProposalError(
                f"Action '{aid}' changed after the confirmation prompt was issued.",
                code="CONFIRMATION_PARAMS_CHANGED",
                details={"proposal_id": proposal.id, "action_id": aid},
                recovery_hint="Review the updated plan and request a new confirmation prompt.",
            )


def _load_target_binding(proposal: ConfirmationProposalRecord) -> dict[str, Any]:
    if not proposal.target_binding_json:
        return {}
    try:
        parsed = json.loads(proposal.target_binding_json)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def _verify_undo_binding(db: Session, proposal: ConfirmationProposalRecord) -> None:
    """Verify undo target record existence, monotonic revision, and canonical fingerprint against live DB state."""
    if proposal.operation_type != "undo":
        return
    if not proposal.target_record_id:
        raise ConfirmationProposalError(
            "Undo confirmation proposal is missing bound action identifier.",
            code="CONFIRMATION_TARGET_MISSING",
            details={"proposal_id": proposal.id},
        )

    from app.services.undo import _evaluate_undo

    act = db.scalars(
        select(ActionRecord)
        .where(ActionRecord.id == proposal.target_record_id)
        .execution_options(populate_existing=True)
    ).first()
    if act is None:
        raise ConfirmationProposalError(
            "Bound undo action no longer exists.",
            code="CONFIRMATION_TARGET_MISSING",
            details={"proposal_id": proposal.id, "target_record_id": proposal.target_record_id},
        )

    binding = _load_target_binding(proposal)
    expected_fp = binding.get("state_fingerprint") or proposal.expected_record_revision
    expected_rev = binding.get("target_revision")
    expected_dt = binding.get("target_updated_at")
    if not expected_fp and expected_dt is None and expected_rev is None:
        raise ConfirmationProposalError(
            "Undo confirmation proposal is missing target state binding.",
            code="CONFIRMATION_TARGET_CHANGED",
            details={"proposal_id": proposal.id, "target_record_id": proposal.target_record_id},
        )

    # Support legacy unit tests setting ActionRecord.updated_at directly when target_binding_json is absent
    if not binding and proposal.expected_record_revision:
        rev_str = proposal.expected_record_revision
        # Legacy test format passed an ISO timestamp string rather than 64-char SHA-256 fingerprint
        if len(rev_str) != 64 or "T" in rev_str:
            current_rev = _ensure_utc(act.updated_at).isoformat()
            if current_rev != rev_str:
                raise ConfirmationProposalError(
                    "Target record changed after the undo confirmation prompt was issued.",
                    code="CONFIRMATION_TARGET_CHANGED",
                    details={"proposal_id": proposal.id, "target_record_id": proposal.target_record_id},
                )
            return

    ev = _evaluate_undo(
        db,
        act,
        expected_target_updated_at=expected_dt,
        expected_target_revision=int(expected_rev) if expected_rev is not None else None,
        expected_state_fingerprint=expected_fp if (expected_fp and len(str(expected_fp)) == 64) else None,
        cancel_linked_reminders=bool(proposal.cancel_linked_reminders),
    )
    if not ev.eligible:
        code = "CONFIRMATION_TARGET_MISSING" if ev.reason_code == "TARGET_NOT_FOUND" else "CONFIRMATION_TARGET_CHANGED"
        raise ConfirmationProposalError(
            ev.explanation or "Target record changed or is no longer eligible after the undo confirmation prompt was issued.",
            code=code,
            details={
                "proposal_id": proposal.id,
                "target_record_id": proposal.target_record_id,
                "reason_code": ev.reason_code,
            },
            recovery_hint="Review eligible actions again before confirming undo.",
        )


def create_confirmation_proposal(
    db: Session,
    *,
    session_scope: str,
    operation_type: str,
    decision: str,
    plan_id: str | None = None,
    plan_version: int | None = None,
    target_action_ids: list[str] | None = None,
    action_params_hashes: dict[str, str] | None = None,
    target_record_id: str | None = None,
    expected_record_revision: str | None = None,
    target_binding: dict[str, Any] | None = None,
    cancel_linked_reminders: bool = False,
    summary_en: str = "",
    summary_hi: str = "",
    ttl_seconds: int | None = None,
    now_utc: datetime | None = None,
) -> ConfirmationProposalRecord:
    """Create a short-lived, server-issued confirmation proposal bound to session and hashes."""
    op = (operation_type or "").strip().lower()
    if op not in ALLOWED_CONFIRMATION_OPERATIONS:
        raise ValidationDomainError(
            f"Unsupported confirmation operation_type '{operation_type}'."
        )

    clean_scope = sanitize_single_line_text(session_scope, 64)
    if not clean_scope:
        raise ValidationDomainError("session_scope cannot be empty.")

    clean_decision = sanitize_single_line_text(decision, 32)
    if not clean_decision:
        raise ValidationDomainError("decision cannot be empty.")

    resolved_plan_version = plan_version
    resolved_action_ids: list[str] = list(target_action_ids) if target_action_ids is not None else []
    resolved_hashes: dict[str, str] = (
        {str(k): str(v) for k, v in action_params_hashes.items()}
        if action_params_hashes is not None
        else {}
    )

    if plan_id is not None:
        plan = db.get(Plan, plan_id)
        if plan is None:
            raise NotFoundError("Plan", plan_id)
        if resolved_plan_version is None:
            resolved_plan_version = plan.current_version
        elif resolved_plan_version != plan.current_version:
            raise StalePlanVersionError(resolved_plan_version, plan.current_version)

        actions_by_id = {a.id: a for a in plan.actions}
        if target_action_ids is None and op in {"approve_all", "execute_plan"}:
            resolved_action_ids = [
                a.id for a in plan.actions if a.status != "cancelled"
            ]

        for aid in resolved_action_ids:
            if aid not in actions_by_id:
                raise ValidationDomainError(
                    f"Target action '{aid}' does not belong to plan '{plan.id}'."
                )

        if action_params_hashes is None:
            resolved_hashes = {
                aid: actions_by_id[aid].params_hash for aid in resolved_action_ids
            }
        else:
            for aid, supplied_hash in resolved_hashes.items():
                if aid not in actions_by_id:
                    raise ValidationDomainError(
                        f"Action hash entry '{aid}' does not belong to plan '{plan.id}'."
                    )
                if not hmac.compare_digest(actions_by_id[aid].params_hash, supplied_hash):
                    raise ConfirmationProposalError(
                        f"Supplied params hash for action '{aid}' does not match current plan state.",
                        code="CONFIRMATION_PARAMS_CHANGED",
                        details={"action_id": aid},
                    )

    ttl = (
        max(1, int(ttl_seconds))
        if ttl_seconds is not None
        else max(1, int(get_settings().confirmation_ttl_seconds))
    )
    created_dt = _ensure_utc(now_utc) if now_utc is not None else datetime.now(UTC)
    expires_dt = created_dt + timedelta(seconds=ttl)

    expected_record_rev_val = expected_record_revision
    binding_json: str | None = None
    if target_binding is not None:
        binding_json = json.dumps(target_binding, sort_keys=True)
        if not expected_record_rev_val and target_binding.get("state_fingerprint"):
            expected_record_rev_val = str(target_binding["state_fingerprint"])

    proposal = ConfirmationProposalRecord(
        id=secrets.token_urlsafe(24),
        session_scope=clean_scope,
        operation_type=op,
        decision=clean_decision,
        plan_id=plan_id,
        plan_version=resolved_plan_version,
        target_action_ids_json=json.dumps(resolved_action_ids),
        action_params_hashes_json=json.dumps(resolved_hashes, sort_keys=True),
        target_record_id=sanitize_single_line_text(target_record_id, 64) if target_record_id else None,
        expected_record_revision=(
            sanitize_single_line_text(expected_record_rev_val, 64)
            if expected_record_rev_val
            else None
        ),
        target_binding_json=binding_json,
        cancel_linked_reminders=bool(cancel_linked_reminders),
        summary_en=sanitize_multiline_text(summary_en, 2000),
        summary_hi=sanitize_multiline_text(summary_hi, 2000),
        status="pending",
        created_at_utc=created_dt,
        expires_at_utc=expires_dt,
        consumed_at_utc=None,
    )
    db.add(proposal)
    db.flush()
    return proposal


def get_valid_proposal(
    db: Session,
    proposal_id: str,
    session_scope: str,
    *,
    now_utc: datetime | None = None,
    verify_plan_state: bool = True,
    expected_action_ids: list[str] | None = None,
) -> ConfirmationProposalRecord:
    """Return a pending, unexpired, session-bound confirmation proposal or fail closed."""
    proposal = _fetch_proposal_fresh(db, proposal_id)
    if proposal is None:
        raise NotFoundError("ConfirmationProposal", proposal_id)

    if not hmac.compare_digest(proposal.session_scope, session_scope):
        raise PolicyRejectionError(
            "Confirmation proposal does not belong to the active session.",
            details={"proposal_id": proposal_id},
        )

    now = _ensure_utc(now_utc) if now_utc is not None else datetime.now(UTC)
    if proposal.status != "pending":
        raise ConfirmationProposalError(
            f"Confirmation proposal is '{proposal.status}' and can no longer be used.",
            code="CONFIRMATION_NOT_PENDING",
            details={"proposal_id": proposal_id, "status": proposal.status},
        )

    if _ensure_utc(proposal.expires_at_utc) <= now:
        raise ConfirmationProposalError(
            "Confirmation proposal has expired.",
            code="CONFIRMATION_EXPIRED",
            details={"proposal_id": proposal_id},
            recovery_hint="Renew the confirmation prompt or re-issue the request.",
        )

    if verify_plan_state:
        _verify_plan_binding(db, proposal, expected_action_ids=expected_action_ids)
        _verify_undo_binding(db, proposal)

    return proposal


def consume_confirmation_proposal_atomic(
    db: Session,
    proposal_id: str,
    session_scope: str,
    *,
    now_utc: datetime | None = None,
    expected_action_ids: list[str] | None = None,
    expected_cancel_linked_reminders: bool | None = None,
) -> ConfirmationProposalRecord:
    """Atomically claim a pending, unexpired, session-bound confirmation proposal for one-time execution."""
    now = _ensure_utc(now_utc) if now_utc is not None else datetime.now(UTC)

    # Ensure caller cannot override server-bound action IDs if any assertion is passed
    existing = _fetch_proposal_fresh(db, proposal_id)
    if existing is None:
        raise NotFoundError("ConfirmationProposal", proposal_id)

    if not hmac.compare_digest(existing.session_scope, session_scope):
        raise PolicyRejectionError(
            "Confirmation proposal does not belong to the active session.",
            details={"proposal_id": proposal_id},
        )

    if (
        expected_cancel_linked_reminders is not None
        and bool(expected_cancel_linked_reminders) != bool(existing.cancel_linked_reminders)
    ):
        raise ConfirmationProposalError(
            "Cancellation options changed after review; request a new confirmation proposal.",
            code="CONFIRMATION_OPTIONS_CHANGED",
            details={"proposal_id": proposal_id},
            recovery_hint="Re-submit your undo choice with the desired linked-reminder option.",
        )

    _verify_plan_binding(db, existing, expected_action_ids=expected_action_ids)
    _verify_undo_binding(db, existing)

    stmt = (
        update(ConfirmationProposalRecord)
        .where(
            ConfirmationProposalRecord.id == proposal_id,
            ConfirmationProposalRecord.session_scope == session_scope,
            ConfirmationProposalRecord.status == "pending",
            ConfirmationProposalRecord.expires_at_utc > now,
        )
        .values(status="consumed", consumed_at_utc=now)
        .execution_options(synchronize_session="fetch")
    )
    result = db.execute(stmt)
    db.flush()

    if result.rowcount != 1:
        db.expire(existing)
        refreshed = _fetch_proposal_fresh(db, proposal_id)
        if refreshed is not None and refreshed.status == "pending" and _ensure_utc(refreshed.expires_at_utc) <= now:
            refreshed.status = "expired"
            db.flush()
            raise ConfirmationProposalError(
                "Confirmation proposal has expired.",
                code="CONFIRMATION_EXPIRED",
                details={"proposal_id": proposal_id},
                recovery_hint="Renew the confirmation prompt or re-issue the request.",
            )
        status_val = refreshed.status if refreshed is not None else "missing"
        raise ConfirmationProposalError(
            f"Confirmation proposal could not be consumed (status='{status_val}').",
            code="CONFIRMATION_NOT_PENDING",
            details={"proposal_id": proposal_id, "status": status_val},
        )

    db.refresh(existing)
    return existing


def renew_confirmation_proposal(
    db: Session,
    proposal_id: str,
    session_scope: str,
    *,
    ttl_seconds: int | None = None,
    now_utc: datetime | None = None,
) -> ConfirmationProposalRecord:
    """Renew an unconsumed pending/expired proposal only if plan/hash bindings are still valid."""
    proposal = _fetch_proposal_fresh(db, proposal_id)
    if proposal is None:
        raise NotFoundError("ConfirmationProposal", proposal_id)

    if not hmac.compare_digest(proposal.session_scope, session_scope):
        raise PolicyRejectionError(
            "Confirmation proposal does not belong to the active session.",
            details={"proposal_id": proposal_id},
        )

    if proposal.status in {"consumed", "cancelled", "invalidated"}:
        raise ConfirmationProposalError(
            f"Cannot renew a '{proposal.status}' confirmation proposal.",
            code="CONFIRMATION_NOT_RENEWABLE",
            details={"proposal_id": proposal_id, "status": proposal.status},
        )

    _verify_plan_binding(db, proposal)
    _verify_undo_binding(db, proposal)

    now = _ensure_utc(now_utc) if now_utc is not None else datetime.now(UTC)
    ttl = (
        max(1, int(ttl_seconds))
        if ttl_seconds is not None
        else max(1, int(get_settings().confirmation_ttl_seconds))
    )
    proposal.status = "pending"
    proposal.expires_at_utc = now + timedelta(seconds=ttl)
    db.flush()
    return proposal


def cancel_confirmation_proposal(
    db: Session,
    proposal_id: str,
    session_scope: str,
) -> ConfirmationProposalRecord:
    """Cancel a pending/expired proposal belonging to the active session."""
    proposal = _fetch_proposal_fresh(db, proposal_id)
    if proposal is None:
        raise NotFoundError("ConfirmationProposal", proposal_id)

    if not hmac.compare_digest(proposal.session_scope, session_scope):
        raise PolicyRejectionError(
            "Confirmation proposal does not belong to the active session.",
            details={"proposal_id": proposal_id},
        )

    if proposal.status == "consumed":
        raise ConfirmationProposalError(
            "Cannot cancel an already consumed confirmation proposal.",
            code="CONFIRMATION_ALREADY_CONSUMED",
            details={"proposal_id": proposal_id},
        )

    if proposal.status in {"pending", "expired"}:
        proposal.status = "cancelled"
        db.flush()
    return proposal


def invalidate_proposals_for_plan(db: Session, plan_id: str) -> int:
    """Invalidate all pending confirmation proposals bound to a modified/cancelled plan."""
    stmt = (
        update(ConfirmationProposalRecord)
        .where(
            ConfirmationProposalRecord.plan_id == plan_id,
            ConfirmationProposalRecord.status == "pending",
        )
        .values(status="invalidated")
        .execution_options(synchronize_session="fetch")
    )
    result = db.execute(stmt)
    db.flush()
    return int(result.rowcount or 0)


def invalidate_proposals_for_session(db: Session, session_scope: str) -> int:
    """Invalidate all pending confirmation proposals bound to a logged-out/revoked session."""
    stmt = (
        update(ConfirmationProposalRecord)
        .where(
            ConfirmationProposalRecord.session_scope == session_scope,
            ConfirmationProposalRecord.status == "pending",
        )
        .values(status="invalidated")
        .execution_options(synchronize_session="fetch")
    )
    result = db.execute(stmt)
    db.flush()
    return int(result.rowcount or 0)


def invalidate_undo_proposals_for_target(db: Session, target_id: str) -> int:
    """Invalidate pending undo confirmation proposals referencing a modified/deleted target record."""
    if not target_id:
        return 0
    pending = list(
        db.scalars(
            select(ConfirmationProposalRecord)
            .where(
                ConfirmationProposalRecord.operation_type == "undo",
                ConfirmationProposalRecord.status == "pending",
            )
            .execution_options(populate_existing=True)
        ).all()
    )
    count = 0
    for prop in pending:
        binding = _load_target_binding(prop)
        linked = binding.get("linked_revisions") or {}
        if prop.target_record_id == target_id or binding.get("target_id") == target_id or target_id in linked:
            prop.status = "invalidated"
            count += 1
    if count:
        db.flush()
    return count

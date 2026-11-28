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


def _verify_undo_binding(db: Session, proposal: ConfirmationProposalRecord) -> None:
    """Verify undo target record revision hasn't drifted since proposal issuance."""
    if proposal.operation_type != "undo" or not proposal.target_record_id:
        return
    if not proposal.expected_record_revision:
        return
    act = db.get(ActionRecord, proposal.target_record_id)
    if act is None:
        return
    current_rev = _ensure_utc(act.updated_at).isoformat()
    if current_rev != proposal.expected_record_revision:
        raise ConfirmationProposalError(
            "Target record changed after the undo confirmation prompt was issued.",
            code="CONFIRMATION_TARGET_CHANGED",
            details={"proposal_id": proposal.id, "target_record_id": proposal.target_record_id},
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
            sanitize_single_line_text(expected_record_revision, 64)
            if expected_record_revision
            else None
        ),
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

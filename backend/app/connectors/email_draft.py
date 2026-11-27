from __future__ import annotations

from typing import Any
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.base import ConnectorExecutionResult
from app.core.security import sanitize_multiline_text, sanitize_single_line_text
from app.persistence.models import CommunicationDraft, Contact
from app.schemas.actions import ActionStatus, ActionType, ErrorClassification
from app.schemas.api import validate_email_field

_MAX_MAILTO_URL_LEN = 1800


class EmailDraftConnector:
    name = "email_draft"
    supported_action_types = (ActionType.EMAIL_DRAFT,)
    required_capability = "email_draft_prepare"
    required_permission = "email.prepare.draft"
    requires_confirmation = True
    risk_level = "medium"

    def is_available(self) -> tuple[bool, str]:
        return True, "Local email draft and mailto composer preparation available"

    def execute(
        self,
        db: Session,
        action_id: str,
        plan_id: str,
        params: dict[str, Any],
        resolved_deps: dict[str, dict[str, Any]],
    ) -> ConnectorExecutionResult:
        existing = db.scalars(
            select(CommunicationDraft).where(CommunicationDraft.action_id == action_id)
        ).first()
        if existing is not None:
            return ConnectorExecutionResult(
                final_status=ActionStatus.AWAITING_USER_ACTION,
                summary=f"Email draft already saved locally for {existing.recipient_name}. Ready to open email composer (not delivered).",
                external_ref=existing.id,
                payload={
                    "draft_id": existing.id,
                    "channel": "email",
                    "recipient_name": existing.recipient_name,
                    "recipient_email": existing.recipient_address,
                    "subject": existing.subject,
                    "body": existing.body,
                    "mailto_url": existing.action_url,
                    "copy_required": existing.action_url is None,
                    "classification": "draft_saved_locally",
                },
            )

        contact_id = params.get("contact_id")
        contact = db.get(Contact, contact_id) if contact_id else None
        raw_email = params.get("recipient_email") or (contact.email if contact else None)
        recipient_name = sanitize_single_line_text(
            str(params.get("recipient_name") or (contact.name if contact else params.get("recipient_query", ""))),
            120,
        )

        if not raw_email:
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary=f"No email address is available for {recipient_name or 'the recipient'}.",
                error_code="MISSING_EMAIL",
                error_message="Recipient email address is required.",
                error_classification=ErrorClassification.VALIDATION,
            )

        clean_email_input = sanitize_single_line_text(str(raw_email), 254)
        try:
            normalized_email = validate_email_field(clean_email_input)
        except ValueError:
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary="Recipient email address format is invalid.",
                error_code="INVALID_EMAIL",
                error_message="Email address failed validation.",
                error_classification=ErrorClassification.VALIDATION,
            )

        # Strict header-injection prevention on subject & recipient
        subject = sanitize_single_line_text(str(params.get("subject", "Update from AutoCore")), 300)
        body = sanitize_multiline_text(str(params.get("body", "")), 4000)
        if not body:
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary="Email body cannot be empty.",
                error_code="EMPTY_BODY",
                error_message="Email body is required.",
                error_classification=ErrorClassification.VALIDATION,
            )

        mailto_candidate = f"mailto:{quote(normalized_email, safe='@.')}?subject={quote(subject, safe='')}&body={quote(body, safe='')}"
        mailto_url = mailto_candidate if len(mailto_candidate) <= _MAX_MAILTO_URL_LEN else None

        draft = CommunicationDraft(
            action_id=action_id,
            channel="email",
            contact_id=contact.id if contact else None,
            recipient_name=recipient_name,
            recipient_address=normalized_email,
            subject=subject,
            body=body,
            action_url=mailto_url,
            status="draft_saved_locally" if mailto_url is None else "ready_to_open_composer",
        )
        db.add(draft)
        db.flush()

        summary_suffix = (
            "Ready to open your email app (not sent automatically)."
            if mailto_url
            else "Saved locally; body exceeds mailto URL limit, so copy the draft text into your email app."
        )
        return ConnectorExecutionResult(
            final_status=ActionStatus.AWAITING_USER_ACTION,
            summary=f"Email draft saved locally for {recipient_name} ({normalized_email}). {summary_suffix}",
            external_ref=draft.id,
            payload={
                "draft_id": draft.id,
                "channel": "email",
                "recipient_name": draft.recipient_name,
                "recipient_email": draft.recipient_address,
                "subject": draft.subject,
                "body": draft.body,
                "mailto_url": draft.action_url,
                "copy_required": draft.action_url is None,
                "classification": draft.status,
            },
        )

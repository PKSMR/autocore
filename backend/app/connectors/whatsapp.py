from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.base import ConnectorExecutionResult
from app.core.security import sanitize_multiline_text, sanitize_single_line_text
from app.persistence.models import CommunicationDraft, Contact
from app.schemas.actions import ActionStatus, ActionType, ErrorClassification
from app.services.contacts import normalize_phone


class WhatsAppPrepareConnector:
    name = "whatsapp_prepare"
    supported_action_types = (ActionType.WHATSAPP_PREPARE,)
    required_capability = "whatsapp_link_prepare"
    required_permission = "messaging.prepare.whatsapp"
    requires_confirmation = True
    risk_level = "medium"

    def is_available(self) -> tuple[bool, str]:
        return True, "WhatsApp chat link preparation available (user must press Send in WhatsApp)"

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
                summary=f"WhatsApp message prepared for {existing.recipient_name}. Open the link and press Send in WhatsApp.",
                external_ref=existing.id,
                payload={
                    "draft_id": existing.id,
                    "channel": "whatsapp",
                    "recipient_name": existing.recipient_name,
                    "recipient_phone": existing.recipient_address,
                    "message": existing.body,
                    "whatsapp_url": existing.action_url,
                    "classification": "ready_to_send_awaiting_user_action",
                },
            )

        contact_id = params.get("contact_id")
        contact = db.get(Contact, contact_id) if contact_id else None
        raw_phone = params.get("phone_e164") or (contact.phone_e164 if contact else None)
        recipient_name = sanitize_single_line_text(
            str(params.get("recipient_name") or (contact.name if contact else params.get("recipient_query", ""))),
            120,
        )

        if not raw_phone:
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary=f"No validated phone number is available for {recipient_name or 'the recipient'}.",
                error_code="MISSING_PHONE",
                error_message="Recipient phone number is required to prepare a WhatsApp link.",
                error_classification=ErrorClassification.VALIDATION,
            )

        try:
            phone_e164 = normalize_phone(str(raw_phone))
        except Exception:
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary="Recipient phone number is invalid.",
                error_code="INVALID_PHONE",
                error_message="Phone number failed E.164 validation.",
                error_classification=ErrorClassification.VALIDATION,
            )

        assert phone_e164 is not None
        digits_only = re.sub(r"\D", "", phone_e164)
        message = sanitize_multiline_text(str(params.get("message", "")), 2000)
        if not message:
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary="WhatsApp message text cannot be empty.",
                error_code="EMPTY_MESSAGE",
                error_message="Message body is required.",
                error_classification=ErrorClassification.VALIDATION,
            )

        wa_url = f"https://wa.me/{digits_only}?text={quote(message, safe='')}"

        draft = CommunicationDraft(
            action_id=action_id,
            channel="whatsapp",
            contact_id=contact.id if contact else None,
            recipient_name=recipient_name,
            recipient_address=phone_e164,
            subject=None,
            body=message,
            action_url=wa_url,
            status="awaiting_user_action",
        )
        db.add(draft)
        db.flush()

        return ConnectorExecutionResult(
            final_status=ActionStatus.AWAITING_USER_ACTION,
            summary=(
                f"WhatsApp message prepared for {recipient_name} ({phone_e164}). "
                "Not sent automatically — open WhatsApp link and press Send."
            ),
            external_ref=draft.id,
            payload={
                "draft_id": draft.id,
                "channel": "whatsapp",
                "recipient_name": draft.recipient_name,
                "recipient_phone": draft.recipient_address,
                "message": draft.body,
                "whatsapp_url": draft.action_url,
                "classification": "ready_to_send_awaiting_user_action",
            },
        )

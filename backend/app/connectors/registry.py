from __future__ import annotations

from typing import Any

from app.connectors.base import Connector
from app.connectors.email_draft import EmailDraftConnector
from app.connectors.local_calendar import (
    LocalCalendarConnector,
    LocalCalendarExportConnector,
    LocalCalendarRescheduleConnector,
)
from app.connectors.local_reminders import (
    LocalReminderCancelConnector,
    LocalReminderConnector,
    LocalReminderRescheduleConnector,
)
from app.connectors.local_tasks import (
    LocalTaskCompleteConnector,
    LocalTaskCreateConnector,
    LocalTaskRenameConnector,
    LocalTaskReopenConnector,
)
from app.connectors.whatsapp import WhatsAppPrepareConnector
from app.core.config import Settings
from app.schemas.actions import ActionType


class ConnectorRegistry:
    """Central typed registry mapping allowlisted action types to connectors."""

    def __init__(self) -> None:
        self._by_action: dict[ActionType, Connector] = {}
        for connector in (
            LocalCalendarConnector(),
            LocalCalendarExportConnector(),
            LocalCalendarRescheduleConnector(),
            LocalTaskCreateConnector(),
            LocalTaskCompleteConnector(),
            LocalTaskReopenConnector(),
            LocalTaskRenameConnector(),
            LocalReminderConnector(),
            LocalReminderRescheduleConnector(),
            LocalReminderCancelConnector(),
            WhatsAppPrepareConnector(),
            EmailDraftConnector(),
        ):
            for action_type in connector.supported_action_types:
                self._by_action[action_type] = connector

    def get_for_action_type(self, action_type: ActionType | str) -> Connector | None:
        try:
            key = action_type if isinstance(action_type, ActionType) else ActionType(action_type)
        except ValueError:
            return None
        return self._by_action.get(key)

    def list_supported_action_types(self) -> list[str]:
        return [t.value for t in self._by_action.keys()]

    def describe_capabilities(self, settings: Settings) -> dict[str, dict[str, Any]]:
        caps: dict[str, dict[str, Any]] = {}
        seen: set[str] = set()
        for connector in self._by_action.values():
            if connector.name in seen:
                continue
            seen.add(connector.name)
            avail, detail = connector.is_available()
            caps[connector.name] = {
                "available": avail,
                "mode": "local",
                "detail": detail,
                "supported_actions": [t.value for t in connector.supported_action_types],
            }

        # Optional P1 external connectors (honestly reported as not configured in standalone mode)
        google_configured = bool(settings.google_oauth_client_id and settings.google_oauth_client_secret)
        caps["google_calendar"] = {
            "available": False,
            "configured": google_configured,
            "mode": "optional_external",
            "detail": "Optional P1 integration; not enabled in default keyless standalone mode.",
            "supported_actions": [],
        }
        caps["gmail"] = {
            "available": False,
            "configured": google_configured,
            "mode": "optional_external",
            "detail": "Optional P1 integration; not enabled in default keyless standalone mode.",
            "supported_actions": [],
        }
        return caps


_registry = ConnectorRegistry()


def get_connector_registry() -> ConnectorRegistry:
    return _registry

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from sqlalchemy.orm import Session

from app.schemas.actions import ActionStatus, ActionType, ErrorClassification


@dataclass(slots=True)
class ConnectorExecutionResult:
    """Truthful outcome returned by a connector."""

    final_status: ActionStatus
    summary: str
    external_ref: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    error_code: str | None = None
    error_message: str | None = None
    error_classification: ErrorClassification | None = None
    retryable: bool = False


class Connector(Protocol):
    name: str
    supported_action_types: tuple[ActionType, ...]
    required_capability: str
    required_permission: str
    requires_confirmation: bool
    risk_level: str

    def is_available(self) -> tuple[bool, str]: ...

    def execute(
        self,
        db: Session,
        action_id: str,
        plan_id: str,
        params: dict[str, Any],
        resolved_deps: dict[str, dict[str, Any]],
    ) -> ConnectorExecutionResult: ...

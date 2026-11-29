from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.base import ConnectorExecutionResult
from app.core.security import sanitize_multiline_text, sanitize_single_line_text
from app.persistence.models import TaskItem
from app.planning.datetime_resolver import get_zoneinfo
from app.schemas.actions import ActionStatus, ActionType, ErrorClassification


class LocalTaskCreateConnector:
    name = "local_task_create"
    supported_action_types = (ActionType.TASK_CREATE,)
    required_capability = "local_tasks"
    required_permission = "tasks.write.local"
    requires_confirmation = True
    risk_level = "low"

    def is_available(self) -> tuple[bool, str]:
        return True, "Local SQLite task manager available"

    def execute(
        self,
        db: Session,
        action_id: str,
        plan_id: str,
        params: dict[str, Any],
        resolved_deps: dict[str, dict[str, Any]],
    ) -> ConnectorExecutionResult:
        existing = db.scalars(select(TaskItem).where(TaskItem.action_id == action_id)).first()
        if existing is not None:
            return ConnectorExecutionResult(
                final_status=ActionStatus.COMPLETED,
                summary=f"Task already created: '{existing.title}'.",
                external_ref=existing.id,
                payload={"task_id": existing.id, "status": existing.status},
            )

        title = sanitize_single_line_text(str(params.get("title", "")), 200)
        if not title:
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary="Task title cannot be empty.",
                error_code="MISSING_TITLE",
                error_message="Task title is required.",
                error_classification=ErrorClassification.VALIDATION,
            )

        due_raw = params.get("due_at_utc")
        due_at = None
        if due_raw:
            due_at = datetime.fromisoformat(due_raw) if isinstance(due_raw, str) else due_raw
            if due_at.tzinfo is None:
                due_at = due_at.replace(tzinfo=timezone.utc)
            due_at = due_at.astimezone(timezone.utc)

        tz = get_zoneinfo(str(params.get("timezone") or "Asia/Kolkata"))
        description = sanitize_multiline_text(str(params["description"]), 2000) if params.get("description") else None

        task = TaskItem(
            action_id=action_id,
            plan_id=plan_id,
            title=title,
            description=description,
            due_at_utc=due_at,
            timezone=str(tz),
            status="pending",
        )
        db.add(task)
        db.flush()

        return ConnectorExecutionResult(
            final_status=ActionStatus.COMPLETED,
            summary=f"Task created: '{task.title}'.",
            external_ref=task.id,
            payload={
                "task_id": task.id,
                "title": task.title,
                "status": task.status,
                "target_revision": task.revision,
            },
        )


class LocalTaskCompleteConnector:
    name = "local_task_complete"
    supported_action_types = (ActionType.TASK_COMPLETE,)
    required_capability = "local_tasks"
    required_permission = "tasks.write.local"
    requires_confirmation = True
    risk_level = "low"

    def is_available(self) -> tuple[bool, str]:
        return True, "Local SQLite task manager available"

    def execute(
        self,
        db: Session,
        action_id: str,
        plan_id: str,
        params: dict[str, Any],
        resolved_deps: dict[str, dict[str, Any]],
    ) -> ConnectorExecutionResult:
        task_id = params.get("task_id")
        task: TaskItem | None = db.get(TaskItem, task_id) if task_id else None

        if task is None and params.get("task_title_query"):
            q = str(params["task_title_query"]).strip().lower()
            candidates = list(db.scalars(select(TaskItem).where(TaskItem.status == "pending")).all())
            matches = [t for t in candidates if q in t.title.lower()]
            if len(matches) == 1:
                task = matches[0]
            elif len(matches) > 1:
                return ConnectorExecutionResult(
                    final_status=ActionStatus.FAILED,
                    summary="Multiple pending tasks match that name. Please select the exact task.",
                    error_code="AMBIGUOUS_TASK",
                    error_message="Multiple tasks matched task_title_query.",
                    error_classification=ErrorClassification.VALIDATION,
                )

        if task is None:
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary="Could not find the requested task to mark complete.",
                error_code="TASK_NOT_FOUND",
                error_message="Target task not found.",
                error_classification=ErrorClassification.VALIDATION,
            )

        if task.status != "completed":
            task.status = "completed"
            task.completed_at = datetime.now(timezone.utc)
            db.flush()

        return ConnectorExecutionResult(
            final_status=ActionStatus.COMPLETED,
            summary=f"Task marked completed: '{task.title}'.",
            external_ref=task.id,
            payload={
                "task_id": task.id,
                "status": task.status,
                "target_revision": task.revision,
            },
        )


def _find_task_by_id_or_query(
    db: Session,
    task_id: str | None,
    query: str | None,
    preferred_status: str | None = None,
) -> tuple[TaskItem | None, str | None]:
    if task_id:
        return db.get(TaskItem, task_id), None
    if query:
        q = str(query).strip().lower()
        if q:
            stmt = select(TaskItem).where(TaskItem.status != "cancelled")
            candidates = list(db.scalars(stmt).all())
            if preferred_status:
                pref_matches = [t for t in candidates if t.status == preferred_status and q in t.title.lower()]
                if len(pref_matches) == 1:
                    return pref_matches[0], None
                if len(pref_matches) > 1:
                    return None, "AMBIGUOUS_TASK"
            matches = [t for t in candidates if q in t.title.lower()]
            if len(matches) == 1:
                return matches[0], None
            if len(matches) > 1:
                return None, "AMBIGUOUS_TASK"
    return None, "TASK_NOT_FOUND"


class LocalTaskReopenConnector:
    name = "local_task_reopen"
    supported_action_types = (ActionType.TASK_REOPEN,)
    required_capability = "local_tasks"
    required_permission = "tasks.write.local"
    requires_confirmation = True
    risk_level = "low"

    def is_available(self) -> tuple[bool, str]:
        return True, "Local SQLite task reopen available"

    def execute(
        self,
        db: Session,
        action_id: str,
        plan_id: str,
        params: dict[str, Any],
        resolved_deps: dict[str, dict[str, Any]],
    ) -> ConnectorExecutionResult:
        task, err = _find_task_by_id_or_query(
            db,
            params.get("task_id"),
            params.get("task_title_query"),
            preferred_status="completed",
        )
        if err == "AMBIGUOUS_TASK":
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary="Multiple tasks match that name. Please select the exact task.",
                error_code="AMBIGUOUS_TASK",
                error_message="Multiple tasks matched task_title_query.",
                error_classification=ErrorClassification.VALIDATION,
            )
        if task is None:
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary="Could not find the requested task to reopen.",
                error_code="TASK_NOT_FOUND",
                error_message="Target task not found.",
                error_classification=ErrorClassification.VALIDATION,
            )

        if task.status != "pending":
            task.status = "pending"
            task.completed_at = None
            db.flush()

        return ConnectorExecutionResult(
            final_status=ActionStatus.COMPLETED,
            summary=f"Task reopened: '{task.title}'.",
            external_ref=task.id,
            payload={"task_id": task.id, "title": task.title, "status": task.status},
        )


class LocalTaskRenameConnector:
    name = "local_task_rename"
    supported_action_types = (ActionType.TASK_RENAME,)
    required_capability = "local_tasks"
    required_permission = "tasks.write.local"
    requires_confirmation = True
    risk_level = "low"

    def is_available(self) -> tuple[bool, str]:
        return True, "Local SQLite task rename available"

    def execute(
        self,
        db: Session,
        action_id: str,
        plan_id: str,
        params: dict[str, Any],
        resolved_deps: dict[str, dict[str, Any]],
    ) -> ConnectorExecutionResult:
        new_title = sanitize_single_line_text(str(params.get("new_title", "")), 200)
        if not new_title:
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary="New task title cannot be empty.",
                error_code="MISSING_TITLE",
                error_message="new_title is required.",
                error_classification=ErrorClassification.VALIDATION,
            )

        task, err = _find_task_by_id_or_query(
            db,
            params.get("task_id"),
            params.get("task_title_query"),
        )
        if err == "AMBIGUOUS_TASK":
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary="Multiple tasks match that name. Please select the exact task.",
                error_code="AMBIGUOUS_TASK",
                error_message="Multiple tasks matched task_title_query.",
                error_classification=ErrorClassification.VALIDATION,
            )
        if task is None or task.status == "cancelled":
            return ConnectorExecutionResult(
                final_status=ActionStatus.FAILED,
                summary="Could not find an active task to rename.",
                error_code="TASK_NOT_FOUND",
                error_message="Target task not found.",
                error_classification=ErrorClassification.VALIDATION,
            )

        old_title = task.title
        task.title = new_title
        db.flush()

        return ConnectorExecutionResult(
            final_status=ActionStatus.COMPLETED,
            summary=f"Task renamed from '{old_title}' to '{task.title}'.",
            external_ref=task.id,
            payload={
                "task_id": task.id,
                "old_title": old_title,
                "title": task.title,
                "status": task.status,
            },
        )

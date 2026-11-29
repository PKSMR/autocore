from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationDomainError
from app.core.security import sanitize_multiline_text, sanitize_single_line_text
from app.persistence.models import CommandTemplate

ALLOWED_TEMPLATE_LANGUAGES = frozenset({"auto", "en", "hi", "hinglish"})
ALLOWED_RECURRENCE_RULES = frozenset({"none", "daily", "weekly"})
MIN_RECURRENCE_INTERVAL = 1
MAX_RECURRENCE_INTERVAL = 365
MAX_RECURRENCE_COUNT = 365

_RECURSIVE_TEMPLATE_PATTERNS = (
    re.compile(r"^\s*/template\b", re.IGNORECASE),
    re.compile(r"\b(?:run|execute|invoke|call|trigger)\s+template\b", re.IGNORECASE),
    re.compile(r"\btemplate\s*:\s*\S+", re.IGNORECASE),
    re.compile(r"\{\{\s*template\b", re.IGNORECASE),
)

_UNSET: Any = object()


def _validate_non_recursive_command_text(command_text: str, template_name: str) -> None:
    for pat in _RECURSIVE_TEMPLATE_PATTERNS:
        if pat.search(command_text):
            raise ValidationDomainError(
                "Template command_text cannot invoke another template recursively."
            )
    norm_name = template_name.strip().lower()
    if norm_name:
        self_invoke = re.compile(
            rf"\b(?:run|execute|invoke|call|trigger)\s+(?:the\s+)?['\"]?{re.escape(norm_name)}['\"]?\b",
            re.IGNORECASE,
        )
        if self_invoke.search(command_text):
            raise ValidationDomainError(
                f"Template '{template_name}' cannot reference or invoke itself recursively."
            )


def _validate_template_fields(
    *,
    name: str,
    command_text: str,
    preferred_language: str,
    recurrence_rule: str,
    recurrence_interval: int,
    recurrence_count: int | None,
) -> tuple[str, str, str, str, int, int | None]:
    clean_name = sanitize_single_line_text(name, 120)
    if not clean_name:
        raise ValidationDomainError("Template name cannot be empty.")

    clean_cmd = sanitize_single_line_text(command_text, 1000)
    if not clean_cmd:
        raise ValidationDomainError("Template command_text cannot be empty.")

    _validate_non_recursive_command_text(clean_cmd, clean_name)

    lang = (preferred_language or "auto").strip().lower()
    if lang not in ALLOWED_TEMPLATE_LANGUAGES:
        raise ValidationDomainError(
            f"Unsupported preferred_language '{preferred_language}'. Expected one of: {', '.join(sorted(ALLOWED_TEMPLATE_LANGUAGES))}."
        )

    rule = (recurrence_rule or "none").strip().lower()
    if rule not in ALLOWED_RECURRENCE_RULES:
        raise ValidationDomainError(
            f"Unsupported recurrence_rule '{recurrence_rule}'. Expected one of: {', '.join(sorted(ALLOWED_RECURRENCE_RULES))}."
        )

    if not isinstance(recurrence_interval, int) or isinstance(recurrence_interval, bool):
        raise ValidationDomainError("recurrence_interval must be an integer.")
    if recurrence_interval < MIN_RECURRENCE_INTERVAL or recurrence_interval > MAX_RECURRENCE_INTERVAL:
        raise ValidationDomainError(
            f"recurrence_interval must be between {MIN_RECURRENCE_INTERVAL} and {MAX_RECURRENCE_INTERVAL}."
        )

    if recurrence_count is not None:
        if not isinstance(recurrence_count, int) or isinstance(recurrence_count, bool):
            raise ValidationDomainError("recurrence_count must be an integer or null.")
        if recurrence_count < 1 or recurrence_count > MAX_RECURRENCE_COUNT:
            raise ValidationDomainError(
                f"recurrence_count must be between 1 and {MAX_RECURRENCE_COUNT}."
            )
        if rule == "none":
            raise ValidationDomainError("recurrence_count cannot be set when recurrence_rule is 'none'.")

    return clean_name, clean_cmd, lang, rule, recurrence_interval, recurrence_count


def list_templates(db: Session, limit: int = 100, offset: int = 0) -> list[CommandTemplate]:
    bounded_limit = max(1, min(int(limit), 500))
    bounded_offset = max(0, int(offset))
    return list(
        db.scalars(
            select(CommandTemplate)
            .order_by(CommandTemplate.name)
            .offset(bounded_offset)
            .limit(bounded_limit)
        ).all()
    )


def get_template(db: Session, template_id: str) -> CommandTemplate:
    tpl = db.get(CommandTemplate, template_id)
    if tpl is None:
        raise NotFoundError("CommandTemplate", template_id)
    return tpl


def create_template(
    db: Session,
    *,
    name: str,
    command_text: str,
    description: str | None = None,
    preferred_language: str = "auto",
    recurrence_rule: str = "none",
    recurrence_interval: int = 1,
    recurrence_count: int | None = None,
) -> CommandTemplate:
    clean_name, clean_cmd, lang, rule, interval, count = _validate_template_fields(
        name=name,
        command_text=command_text,
        preferred_language=preferred_language,
        recurrence_rule=recurrence_rule,
        recurrence_interval=recurrence_interval,
        recurrence_count=recurrence_count,
    )
    norm_name = clean_name.lower()
    existing = db.scalars(
        select(CommandTemplate).where(CommandTemplate.normalized_name == norm_name)
    ).first()
    if existing is not None:
        raise ValidationDomainError(f"A template named '{clean_name}' already exists.")

    clean_desc = sanitize_multiline_text(description, 1000) if description else None
    tpl = CommandTemplate(
        name=clean_name,
        normalized_name=norm_name,
        description=clean_desc or None,
        command_text=clean_cmd,
        preferred_language=lang,
        recurrence_rule=rule,
        recurrence_interval=interval,
        recurrence_count=count,
    )
    db.add(tpl)
    db.flush()
    return tpl


def update_template(
    db: Session,
    template_id: str,
    *,
    name: Any = _UNSET,
    description: Any = _UNSET,
    command_text: Any = _UNSET,
    preferred_language: Any = _UNSET,
    recurrence_rule: Any = _UNSET,
    recurrence_interval: Any = _UNSET,
    recurrence_count: Any = _UNSET,
) -> CommandTemplate:
    tpl = get_template(db, template_id)

    next_name = tpl.name if name is _UNSET else name
    next_cmd = tpl.command_text if command_text is _UNSET else command_text
    next_lang = tpl.preferred_language if preferred_language is _UNSET else preferred_language
    next_rule = tpl.recurrence_rule if recurrence_rule is _UNSET else recurrence_rule
    next_interval = tpl.recurrence_interval if recurrence_interval is _UNSET else recurrence_interval
    next_count = tpl.recurrence_count if recurrence_count is _UNSET else recurrence_count
    if next_rule == "none" and recurrence_count is _UNSET:
        next_count = None

    clean_name, clean_cmd, lang, rule, interval, count = _validate_template_fields(
        name=next_name,
        command_text=next_cmd,
        preferred_language=next_lang,
        recurrence_rule=next_rule,
        recurrence_interval=next_interval,
        recurrence_count=next_count,
    )
    norm_name = clean_name.lower()
    conflict = db.scalars(
        select(CommandTemplate).where(
            CommandTemplate.normalized_name == norm_name,
            CommandTemplate.id != tpl.id,
        )
    ).first()
    if conflict is not None:
        raise ValidationDomainError(f"A template named '{clean_name}' already exists.")

    tpl.name = clean_name
    tpl.normalized_name = norm_name
    tpl.command_text = clean_cmd
    tpl.preferred_language = lang
    tpl.recurrence_rule = rule
    tpl.recurrence_interval = interval
    tpl.recurrence_count = count
    if description is not _UNSET:
        tpl.description = (sanitize_multiline_text(description, 1000) or None) if description else None

    db.flush()
    return tpl


def delete_template(db: Session, template_id: str) -> None:
    tpl = get_template(db, template_id)
    db.delete(tpl)
    db.flush()

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
)
from sqlalchemy import desc, select, update
from sqlalchemy.orm import Session

from app.core.errors import AutoCoreError, PolicyRejectionError, ValidationDomainError
from app.core.security import sanitize_multiline_text, sanitize_single_line_text
from app.persistence.database import transactional_session
from app.persistence.models import (
    CalendarEvent,
    CommandTemplate,
    Contact,
    ImportPreviewRecord,
    InstallationPreference,
    ReminderItem,
    TaskItem,
)
from app.schemas.api import validate_email_field
from app.services.contacts import (
    normalize_phone,
    parse_aliases_payload,
    serialize_aliases_payload,
)
from app.services.templates import (
    ALLOWED_RECURRENCE_RULES,
    ALLOWED_TEMPLATE_LANGUAGES,
    _validate_template_fields,
)

EXPORT_SCHEMA_VERSION = "1.0"
MAX_IMPORT_BYTES = 2 * 1024 * 1024  # 2 MiB
MAX_IMPORT_ENTITIES = 5000
MAX_IMPORT_DEPTH = 12
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
SUPPORTED_CSV_ENTITIES = frozenset({"contacts", "tasks", "calendar_events", "reminders", "templates"})


def parse_strict_bool(value: Any, field_name: str = "value") -> bool:
    """Strictly parse JSON booleans, rejecting strings ('false'/'true'), ints (0/1), and nulls."""
    if type(value) is not bool:
        raise ValidationDomainError(
            f"Field '{field_name}' must be a strict JSON boolean (true or false)."
        )
    return value


def _pydantic_strict_bool(value: Any, info: ValidationInfo) -> bool:
    try:
        return parse_strict_bool(value, info.field_name or "boolean")
    except ValidationDomainError as exc:
        raise ValueError(exc.message) from exc


StrictJSONBool = Annotated[bool, BeforeValidator(_pydantic_strict_bool)]


def _check_json_depth(obj: Any, max_depth: int = MAX_IMPORT_DEPTH, current_depth: int = 1) -> None:
    if current_depth > max_depth:
        raise ValidationDomainError(
            f"Import JSON exceeds maximum allowed nesting depth of {max_depth}."
        )
    if isinstance(obj, dict):
        for val in obj.values():
            _check_json_depth(val, max_depth=max_depth, current_depth=current_depth + 1)
    elif isinstance(obj, list):
        for item in obj:
            _check_json_depth(item, max_depth=max_depth, current_depth=current_depth + 1)


def _validate_strict_timezone(tz_name: str, context: str) -> ZoneInfo:
    cleaned = (tz_name or "").strip()
    if not cleaned or ".." in cleaned or "\\" in cleaned or cleaned.startswith("/"):
        raise ValidationDomainError(f"Invalid timezone '{tz_name}' in {context}.")
    try:
        return ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, ValueError, KeyError) as exc:
        raise ValidationDomainError(f"Unknown IANA timezone '{tz_name}' in {context}.") from exc


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def sanitize_csv_cell(value: Any) -> str:
    """Sanitize spreadsheet cells against CSV formula injection (=, +, -, @, \\t, \\r)."""
    if value is None:
        return ""
    text = str(value)
    if text and text[0] in _FORMULA_PREFIXES:
        return f"'{text}"
    return text


class _ImportStrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class _ImportPreferences(_ImportStrictModel):
    timezone: str = Field(default="Asia/Kolkata", min_length=1, max_length=64)
    preferred_language: Literal["auto", "en", "hi", "hinglish"] = "auto"
    tts_enabled: StrictJSONBool = True
    text_scale: Literal["normal", "large", "xl"] = "normal"
    reduced_motion: StrictJSONBool = False
    demo_mode_enabled: StrictJSONBool = True
    ui_language: str = Field(default="en", min_length=1, max_length=16)
    input_language: str = Field(default="auto", min_length=1, max_length=16)
    assisted_mode: StrictJSONBool = False
    onboarding_completed: StrictJSONBool = False
    default_reminder_offset_minutes: int | None = Field(default=None, ge=0, le=10080)
    default_event_duration_minutes: int = Field(default=60, ge=5, le=1440)
    briefing_on_startup: StrictJSONBool = False


class _ImportContact(_ImportStrictModel):
    id: str | None = Field(default=None, max_length=32)
    name: str = Field(min_length=1, max_length=120)
    phone_e164: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=254)
    relationship_label: str | None = Field(default=None, max_length=64)
    aliases: list[str] = Field(default_factory=list, max_length=20)
    pronunciation_hint: str | None = Field(default=None, max_length=120)
    is_demo: StrictJSONBool = False


class _ImportTask(_ImportStrictModel):
    id: str | None = Field(default=None, max_length=32)
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    due_at_utc: datetime | None = None
    timezone: str = Field(default="Asia/Kolkata", min_length=1, max_length=64)
    status: Literal["pending", "completed", "cancelled"] = "pending"
    completed_at: datetime | None = None


class _ImportCalendarEvent(_ImportStrictModel):
    id: str | None = Field(default=None, max_length=32)
    title: str = Field(min_length=1, max_length=200)
    start_at_utc: datetime
    end_at_utc: datetime
    timezone: str = Field(default="Asia/Kolkata", min_length=1, max_length=64)
    location: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    ics_uid: str | None = Field(default=None, max_length=128)
    status: Literal["confirmed", "cancelled"] = "confirmed"


class _ImportReminder(_ImportStrictModel):
    id: str | None = Field(default=None, max_length=32)
    linked_event_id: str | None = Field(default=None, max_length=32)
    linked_task_id: str | None = Field(default=None, max_length=32)
    title: str = Field(min_length=1, max_length=200)
    remind_at_utc: datetime
    timezone: str = Field(default="Asia/Kolkata", min_length=1, max_length=64)
    offset_minutes: int | None = Field(default=None, ge=0, le=10080)
    status: Literal["scheduled", "delivered", "cancelled"] = "scheduled"
    delivered_at: datetime | None = None


class _ImportTemplate(_ImportStrictModel):
    id: str | None = Field(default=None, max_length=32)
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    command_text: str = Field(min_length=1, max_length=1000)
    preferred_language: str = "auto"
    recurrence_rule: str = "none"
    recurrence_interval: int = Field(default=1, ge=1, le=365)
    recurrence_count: int | None = Field(default=None, ge=1, le=365)


class ImportBundleSchema(_ImportStrictModel):
    schema_version: Literal["1.0"]
    exported_at_utc: datetime | None = None
    preferences: _ImportPreferences | None = None
    contacts: list[_ImportContact] = Field(default_factory=list)
    tasks: list[_ImportTask] = Field(default_factory=list)
    calendar_events: list[_ImportCalendarEvent] = Field(default_factory=list)
    reminders: list[_ImportReminder] = Field(default_factory=list)
    templates: list[_ImportTemplate] = Field(default_factory=list)


def export_user_data_json(db: Session) -> dict[str, Any]:
    """Export personal user data in versioned JSON (excluding secrets, tokens, and audio)."""
    pref = db.get(InstallationPreference, "default")
    pref_dict = (
        {
            "timezone": pref.timezone,
            "preferred_language": pref.preferred_language,
            "tts_enabled": pref.tts_enabled,
            "text_scale": pref.text_scale,
            "reduced_motion": pref.reduced_motion,
            "demo_mode_enabled": pref.demo_mode_enabled,
            "ui_language": pref.ui_language,
            "input_language": pref.input_language,
            "assisted_mode": pref.assisted_mode,
            "onboarding_completed": pref.onboarding_completed,
            "default_reminder_offset_minutes": pref.default_reminder_offset_minutes,
            "default_event_duration_minutes": pref.default_event_duration_minutes,
            "briefing_on_startup": pref.briefing_on_startup,
        }
        if pref is not None
        else None
    )

    contacts_out = []
    for c in db.scalars(select(Contact).order_by(Contact.name)).all():
        aliases, hint = parse_aliases_payload(c.aliases_json)
        contacts_out.append(
            {
                "id": c.id,
                "name": c.name,
                "phone_e164": c.phone_e164,
                "email": c.email,
                "relationship_label": c.relationship_label,
                "aliases": aliases,
                "pronunciation_hint": hint,
                "is_demo": c.is_demo,
            }
        )

    tasks_out = [
        {
            "id": t.id,
            "title": t.title,
            "description": t.description,
            "due_at_utc": _ensure_utc(t.due_at_utc).isoformat() if t.due_at_utc else None,
            "timezone": t.timezone,
            "status": t.status,
            "completed_at": _ensure_utc(t.completed_at).isoformat() if t.completed_at else None,
        }
        for t in db.scalars(select(TaskItem).order_by(TaskItem.created_at)).all()
    ]

    events_out = [
        {
            "id": ev.id,
            "title": ev.title,
            "start_at_utc": _ensure_utc(ev.start_at_utc).isoformat(),
            "end_at_utc": _ensure_utc(ev.end_at_utc).isoformat(),
            "timezone": ev.timezone,
            "location": ev.location,
            "description": ev.description,
            "ics_uid": ev.ics_uid,
            "status": ev.status,
        }
        for ev in db.scalars(select(CalendarEvent).order_by(CalendarEvent.start_at_utc)).all()
    ]

    reminders_out = [
        {
            "id": r.id,
            "linked_event_id": r.linked_event_id,
            "linked_task_id": r.linked_task_id,
            "title": r.title,
            "remind_at_utc": _ensure_utc(r.remind_at_utc).isoformat(),
            "timezone": r.timezone,
            "offset_minutes": r.offset_minutes,
            "status": r.status,
            "delivered_at": _ensure_utc(r.delivered_at).isoformat() if r.delivered_at else None,
        }
        for r in db.scalars(select(ReminderItem).order_by(ReminderItem.remind_at_utc)).all()
    ]

    templates_out = [
        {
            "id": tpl.id,
            "name": tpl.name,
            "description": tpl.description,
            "command_text": tpl.command_text,
            "preferred_language": tpl.preferred_language,
            "recurrence_rule": tpl.recurrence_rule,
            "recurrence_interval": tpl.recurrence_interval,
            "recurrence_count": tpl.recurrence_count,
        }
        for tpl in db.scalars(select(CommandTemplate).order_by(CommandTemplate.name)).all()
    ]

    return {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "exported_at_utc": datetime.now(UTC).isoformat(),
        "preferences": pref_dict,
        "contacts": contacts_out,
        "tasks": tasks_out,
        "calendar_events": events_out,
        "reminders": reminders_out,
        "templates": templates_out,
    }


def export_entities_csv(db: Session, entity_type: str) -> str:
    """Export a single entity table as RFC 4180 CSV with formula-injection sanitization."""
    etype = (entity_type or "").strip().lower()
    if etype not in SUPPORTED_CSV_ENTITIES:
        raise ValidationDomainError(
            f"Unsupported CSV entity_type '{entity_type}'. Expected one of: {', '.join(sorted(SUPPORTED_CSV_ENTITIES))}."
        )

    buf = io.StringIO()
    writer = csv.writer(buf, dialect="excel", lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)

    def write_row(cells: list[Any]) -> None:
        writer.writerow([sanitize_csv_cell(v) for v in cells])

    if etype == "contacts":
        write_row(["id", "name", "phone_e164", "email", "relationship_label", "aliases", "pronunciation_hint", "is_demo"])
        for c in db.scalars(select(Contact).order_by(Contact.name)).all():
            aliases, hint = parse_aliases_payload(c.aliases_json)
            write_row([c.id, c.name, c.phone_e164, c.email, c.relationship_label, ";".join(aliases), hint, c.is_demo])

    elif etype == "tasks":
        write_row(["id", "title", "description", "due_at_utc", "timezone", "status", "completed_at"])
        for t in db.scalars(select(TaskItem).order_by(TaskItem.created_at)).all():
            write_row([
                t.id,
                t.title,
                t.description,
                _ensure_utc(t.due_at_utc).isoformat() if t.due_at_utc else None,
                t.timezone,
                t.status,
                _ensure_utc(t.completed_at).isoformat() if t.completed_at else None,
            ])

    elif etype == "calendar_events":
        write_row(["id", "title", "start_at_utc", "end_at_utc", "timezone", "location", "description", "ics_uid", "status"])
        for ev in db.scalars(select(CalendarEvent).order_by(CalendarEvent.start_at_utc)).all():
            write_row([
                ev.id,
                ev.title,
                _ensure_utc(ev.start_at_utc).isoformat(),
                _ensure_utc(ev.end_at_utc).isoformat(),
                ev.timezone,
                ev.location,
                ev.description,
                ev.ics_uid,
                ev.status,
            ])

    elif etype == "reminders":
        write_row(["id", "title", "remind_at_utc", "timezone", "offset_minutes", "linked_event_id", "linked_task_id", "status"])
        for r in db.scalars(select(ReminderItem).order_by(ReminderItem.remind_at_utc)).all():
            write_row([
                r.id,
                r.title,
                _ensure_utc(r.remind_at_utc).isoformat(),
                r.timezone,
                r.offset_minutes,
                r.linked_event_id,
                r.linked_task_id,
                r.status,
            ])

    elif etype == "templates":
        write_row(["id", "name", "description", "command_text", "preferred_language", "recurrence_rule", "recurrence_interval", "recurrence_count"])
        for tpl in db.scalars(select(CommandTemplate).order_by(CommandTemplate.name)).all():
            write_row([
                tpl.id,
                tpl.name,
                tpl.description,
                tpl.command_text,
                tpl.preferred_language,
                tpl.recurrence_rule,
                tpl.recurrence_interval,
                tpl.recurrence_count,
            ])

    return buf.getvalue()


def _parse_and_validate_bundle(payload: dict[str, Any] | str | bytes) -> ImportBundleSchema:
    if isinstance(payload, bytes):
        if len(payload) > MAX_IMPORT_BYTES:
            raise ValidationDomainError(f"Import payload exceeds maximum size of {MAX_IMPORT_BYTES} bytes.")
        try:
            raw_obj = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValidationDomainError("Invalid UTF-8 JSON import payload.") from exc
    elif isinstance(payload, str):
        raw_bytes = payload.encode("utf-8")
        if len(raw_bytes) > MAX_IMPORT_BYTES:
            raise ValidationDomainError(f"Import payload exceeds maximum size of {MAX_IMPORT_BYTES} bytes.")
        try:
            raw_obj = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ValidationDomainError("Invalid JSON import payload.") from exc
    elif isinstance(payload, dict):
        encoded = json.dumps(payload).encode("utf-8")
        if len(encoded) > MAX_IMPORT_BYTES:
            raise ValidationDomainError(f"Import payload exceeds maximum size of {MAX_IMPORT_BYTES} bytes.")
        raw_obj = payload
    else:
        raise ValidationDomainError("Import payload must be a JSON object, string, or bytes.")

    _check_json_depth(raw_obj, max_depth=MAX_IMPORT_DEPTH)

    try:
        bundle = ImportBundleSchema.model_validate(raw_obj)
    except ValidationError as exc:
        raise ValidationDomainError(
            "Import bundle failed schema validation.",
            details={"errors": [{"loc": [str(p) for p in e["loc"]], "msg": e["msg"]} for e in exc.errors()[:10]]},
        ) from exc

    total_entities = (
        len(bundle.contacts)
        + len(bundle.tasks)
        + len(bundle.calendar_events)
        + len(bundle.reminders)
        + len(bundle.templates)
        + (1 if bundle.preferences is not None else 0)
    )
    if total_entities > MAX_IMPORT_ENTITIES:
        raise ValidationDomainError(f"Import payload exceeds maximum entity limit ({MAX_IMPORT_ENTITIES}).")

    # Domain-level field validations (no DB mutation)
    if bundle.preferences is not None:
        _validate_strict_timezone(bundle.preferences.timezone, "preferences")
    for c in bundle.contacts:
        if c.phone_e164:
            normalize_phone(c.phone_e164)
        if c.email:
            try:
                validate_email_field(c.email)
            except ValueError as exc:
                raise ValidationDomainError(f"Invalid email in contact '{c.name}': {exc}") from exc
    for t in bundle.tasks:
        _validate_strict_timezone(t.timezone, f"task '{t.title}'")
    for ev in bundle.calendar_events:
        _validate_strict_timezone(ev.timezone, f"calendar event '{ev.title}'")
        if _ensure_utc(ev.end_at_utc) <= _ensure_utc(ev.start_at_utc):
            raise ValidationDomainError(f"Calendar event '{ev.title}' has end_at_utc <= start_at_utc.")
    for r in bundle.reminders:
        _validate_strict_timezone(r.timezone, f"reminder '{r.title}'")
    for tpl in bundle.templates:
        if tpl.preferred_language.strip().lower() not in ALLOWED_TEMPLATE_LANGUAGES:
            raise ValidationDomainError(f"Invalid preferred_language in template '{tpl.name}'.")
        if tpl.recurrence_rule.strip().lower() not in ALLOWED_RECURRENCE_RULES:
            raise ValidationDomainError(f"Invalid recurrence_rule in template '{tpl.name}'.")
        _validate_template_fields(
            name=tpl.name,
            command_text=tpl.command_text,
            preferred_language=tpl.preferred_language,
            recurrence_rule=tpl.recurrence_rule,
            recurrence_interval=tpl.recurrence_interval,
            recurrence_count=tpl.recurrence_count,
        )

    return bundle


def compute_bundle_preview_hash(bundle: ImportBundleSchema) -> str:
    """Compute a deterministic SHA-256 hash over the canonical validated import bundle."""
    canonical = json.dumps(
        bundle.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _verify_bundle_relationships(db: Session, bundle: ImportBundleSchema) -> None:
    """Verify reminder foreign-key references point to either an imported entity or an existing DB record."""
    bundle_event_ids = {ev.id for ev in bundle.calendar_events if ev.id}
    bundle_task_ids = {t.id for t in bundle.tasks if t.id}

    for r in bundle.reminders:
        if (
            r.linked_event_id
            and r.linked_event_id not in bundle_event_ids
            and db.get(CalendarEvent, r.linked_event_id) is None
        ):
            raise ValidationDomainError(
                f"Reminder '{r.title}' references unknown linked_event_id '{r.linked_event_id}'."
            )
        if (
            r.linked_task_id
            and r.linked_task_id not in bundle_task_ids
            and db.get(TaskItem, r.linked_task_id) is None
        ):
            raise ValidationDomainError(
                f"Reminder '{r.title}' references unknown linked_task_id '{r.linked_task_id}'."
            )


def _match_existing_contact(db: Session, item: _ImportContact) -> Contact | None:
    if item.id:
        by_id = db.get(Contact, item.id)
        if by_id is not None:
            return by_id
    norm_name = sanitize_single_line_text(item.name, 120).lower()
    by_name = db.scalars(select(Contact).where(Contact.normalized_name == norm_name)).first()
    if by_name is not None:
        return by_name
    if item.phone_e164:
        phone = normalize_phone(item.phone_e164)
        by_phone = db.scalars(select(Contact).where(Contact.phone_e164 == phone)).first()
        if by_phone is not None:
            return by_phone
    if item.email:
        em = validate_email_field(item.email)
        by_email = db.scalars(select(Contact).where(Contact.email == em)).first()
        if by_email is not None:
            return by_email
    return None


def _match_existing_template(db: Session, item: _ImportTemplate) -> CommandTemplate | None:
    norm_name = sanitize_single_line_text(item.name, 120).lower()
    by_name = db.scalars(select(CommandTemplate).where(CommandTemplate.normalized_name == norm_name)).first()
    if by_name is not None:
        return by_name
    if item.id:
        return db.get(CommandTemplate, item.id)
    return None


def _match_existing_event(db: Session, item: _ImportCalendarEvent) -> CalendarEvent | None:
    if item.ics_uid:
        by_uid = db.scalars(select(CalendarEvent).where(CalendarEvent.ics_uid == item.ics_uid)).first()
        if by_uid is not None:
            return by_uid
    if item.id:
        return db.get(CalendarEvent, item.id)
    return None


def compute_db_state_fingerprint(db: Session) -> str:
    """Compute canonical fingerprint across portability domain tables to detect concurrent mutations."""
    contacts = [
        (c.id, c.name, c.phone_e164, c.email, c.relationship_label, _ensure_utc(c.updated_at).isoformat())
        for c in db.scalars(select(Contact).order_by(Contact.id).execution_options(populate_existing=True)).all()
    ]
    tasks = [
        (
            t.id,
            t.title,
            t.description,
            _ensure_utc(t.due_at_utc).isoformat() if t.due_at_utc else None,
            t.status,
            int(getattr(t, "revision", 1) or 1),
            _ensure_utc(t.updated_at).isoformat(),
        )
        for t in db.scalars(select(TaskItem).order_by(TaskItem.id).execution_options(populate_existing=True)).all()
    ]
    events = [
        (
            e.id,
            e.title,
            e.location,
            e.description,
            _ensure_utc(e.start_at_utc).isoformat(),
            _ensure_utc(e.end_at_utc).isoformat(),
            e.status,
            int(getattr(e, "revision", 1) or 1),
            _ensure_utc(e.updated_at).isoformat(),
        )
        for e in db.scalars(select(CalendarEvent).order_by(CalendarEvent.id).execution_options(populate_existing=True)).all()
    ]
    reminders = [
        (
            r.id,
            r.title,
            _ensure_utc(r.remind_at_utc).isoformat(),
            r.offset_minutes,
            r.status,
            int(getattr(r, "revision", 1) or 1),
            _ensure_utc(r.updated_at).isoformat(),
        )
        for r in db.scalars(select(ReminderItem).order_by(ReminderItem.id).execution_options(populate_existing=True)).all()
    ]
    templates = [
        (tp.id, tp.normalized_name, tp.command_text, _ensure_utc(tp.updated_at).isoformat())
        for tp in db.scalars(select(CommandTemplate).order_by(CommandTemplate.id).execution_options(populate_existing=True)).all()
    ]
    pref = db.scalars(
        select(InstallationPreference)
        .where(InstallationPreference.id == "default")
        .execution_options(populate_existing=True)
    ).first()
    pref_sig = (
        (
            pref.timezone,
            pref.preferred_language,
            pref.tts_enabled,
            pref.ui_language,
            _ensure_utc(pref.updated_at).isoformat(),
        )
        if pref is not None
        else None
    )
    canonical = {
        "contacts": contacts,
        "tasks": tasks,
        "events": events,
        "reminders": reminders,
        "templates": templates,
        "preferences": pref_sig,
    }
    return hashlib.sha256(
        json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def preview_import_json(
    db: Session,
    payload: dict[str, Any] | str | bytes,
    *,
    session_scope: str = "local_standalone",
    replace_existing: bool | None = None,
    ttl_seconds: int = 300,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Validate an import bundle, persist a short-lived server preview record, and detect duplicates."""
    bundle = _parse_and_validate_bundle(payload)
    _verify_bundle_relationships(db, bundle)
    preview_hash = compute_bundle_preview_hash(bundle)
    db_fp = compute_db_state_fingerprint(db)
    now_dt = _ensure_utc(now_utc) if now_utc is not None else datetime.now(UTC)
    exp_dt = now_dt + timedelta(seconds=max(1, int(ttl_seconds)))

    duplicate_contacts: list[dict[str, str]] = []
    duplicate_templates: list[dict[str, str]] = []
    duplicate_events: list[dict[str, str]] = []
    duplicate_tasks: list[dict[str, str]] = []
    duplicate_reminders: list[dict[str, str]] = []

    for c in bundle.contacts:
        match = _match_existing_contact(db, c)
        if match is not None:
            duplicate_contacts.append({"incoming_name": c.name, "existing_id": match.id, "existing_name": match.name})

    for tpl in bundle.templates:
        match = _match_existing_template(db, tpl)
        if match is not None:
            duplicate_templates.append({"incoming_name": tpl.name, "existing_id": match.id, "existing_name": tpl.name})

    for ev in bundle.calendar_events:
        match = _match_existing_event(db, ev)
        if match is not None:
            duplicate_events.append({"incoming_title": ev.title, "existing_id": match.id})

    for t in bundle.tasks:
        if t.id and db.get(TaskItem, t.id) is not None:
            duplicate_tasks.append({"incoming_title": t.title, "existing_id": t.id})

    for r in bundle.reminders:
        if r.id and db.get(ReminderItem, r.id) is not None:
            duplicate_reminders.append({"incoming_title": r.title, "existing_id": r.id})

    pref_exists = bundle.preferences is not None and db.get(InstallationPreference, "default") is not None

    rec = ImportPreviewRecord(
        session_scope=sanitize_single_line_text(session_scope, 64) or "local_standalone",
        preview_hash=preview_hash,
        replace_existing=bool(replace_existing) if replace_existing is not None else None,
        db_state_fingerprint=db_fp,
        status="pending",
        created_at_utc=now_dt,
        expires_at_utc=exp_dt,
        consumed_at_utc=None,
    )
    with transactional_session(db):
        db.add(rec)
        db.flush()

    return {
        "schema_version": bundle.schema_version,
        "valid": True,
        "preview_id": rec.id,
        "preview_hash": preview_hash,
        "replace_existing": rec.replace_existing,
        "expires_at_utc": rec.expires_at_utc,
        "counts": {
            "contacts": {
                "total": len(bundle.contacts),
                "new": len(bundle.contacts) - len(duplicate_contacts),
                "duplicates": len(duplicate_contacts),
            },
            "templates": {
                "total": len(bundle.templates),
                "new": len(bundle.templates) - len(duplicate_templates),
                "duplicates": len(duplicate_templates),
            },
            "calendar_events": {
                "total": len(bundle.calendar_events),
                "new": len(bundle.calendar_events) - len(duplicate_events),
                "duplicates": len(duplicate_events),
            },
            "tasks": {
                "total": len(bundle.tasks),
                "new": len(bundle.tasks) - len(duplicate_tasks),
                "duplicates": len(duplicate_tasks),
            },
            "reminders": {
                "total": len(bundle.reminders),
                "new": len(bundle.reminders) - len(duplicate_reminders),
                "duplicates": len(duplicate_reminders),
            },
            "preferences": {
                "included": bundle.preferences is not None,
                "existing_conflict": pref_exists,
            },
        },
        "duplicates": {
            "contacts": duplicate_contacts,
            "templates": duplicate_templates,
            "calendar_events": duplicate_events,
            "tasks": duplicate_tasks,
            "reminders": duplicate_reminders,
            "preferences_conflict": pref_exists,
        },
    }


def apply_import_json(
    db: Session,
    payload: dict[str, Any] | str | bytes,
    replace_existing: bool = False,
    *,
    expected_preview_hash: str | None = None,
    preview_id: str | None = None,
    session_scope: str = "local_standalone",
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Transactionally apply a validated JSON import bundle with single-use preview and state binding."""
    bundle = _parse_and_validate_bundle(payload)
    _verify_bundle_relationships(db, bundle)
    preview_hash = compute_bundle_preview_hash(bundle)
    if expected_preview_hash is not None and not hmac.compare_digest(
        preview_hash, expected_preview_hash
    ):
        raise ValidationDomainError(
            "Import bundle does not match the previewed bundle hash (preview_hash mismatch).",
            details={"expected_preview_hash": expected_preview_hash, "actual_preview_hash": preview_hash},
        )

    now_dt = _ensure_utc(now_utc) if now_utc is not None else datetime.now(UTC)
    clean_scope = sanitize_single_line_text(session_scope, 64) or "local_standalone"
    created = {"contacts": 0, "tasks": 0, "calendar_events": 0, "reminders": 0, "templates": 0, "preferences": 0}
    updated = {"contacts": 0, "tasks": 0, "calendar_events": 0, "reminders": 0, "templates": 0, "preferences": 0}
    skipped = {"contacts": 0, "tasks": 0, "calendar_events": 0, "reminders": 0, "templates": 0, "preferences": 0}

    resolved_preview_id: str | None = None
    replaced_target_ids: list[str] = []

    with transactional_session(db):
        bound_preview: ImportPreviewRecord | None = None
        if preview_id is not None:
            bound_preview = db.scalars(
                select(ImportPreviewRecord)
                .where(ImportPreviewRecord.id == preview_id)
                .execution_options(populate_existing=True)
            ).first()
            if bound_preview is None:
                raise AutoCoreError(
                    code="IMPORT_PREVIEW_NOT_FOUND",
                    message=f"Import preview '{preview_id}' was not found.",
                    status_code=404,
                    recoverable=True,
                )
        elif expected_preview_hash is not None:
            bound_preview = db.scalars(
                select(ImportPreviewRecord)
                .where(
                    ImportPreviewRecord.session_scope == clean_scope,
                    ImportPreviewRecord.preview_hash == expected_preview_hash,
                )
                .order_by(desc(ImportPreviewRecord.created_at_utc))
                .execution_options(populate_existing=True)
            ).first()

        if bound_preview is not None:
            if not hmac.compare_digest(bound_preview.session_scope, clean_scope):
                raise PolicyRejectionError(
                    "Import preview does not belong to the active session.",
                    details={"preview_id": bound_preview.id},
                )
            if not hmac.compare_digest(bound_preview.preview_hash, preview_hash):
                raise ValidationDomainError(
                    "Import bundle does not match the previewed bundle hash (preview_hash mismatch).",
                    details={"preview_id": bound_preview.id},
                )
            if bound_preview.status != "pending":
                raise AutoCoreError(
                    code="IMPORT_PREVIEW_ALREADY_USED",
                    message=f"Import preview has already been '{bound_preview.status}'; preview again before applying.",
                    status_code=409,
                    recoverable=True,
                )
            if _ensure_utc(bound_preview.expires_at_utc) <= now_dt:
                bound_preview.status = "expired"
                db.flush()
                raise AutoCoreError(
                    code="IMPORT_PREVIEW_EXPIRED",
                    message="Import preview has expired; preview the bundle again before applying.",
                    status_code=409,
                    recoverable=True,
                )
            if (
                bound_preview.replace_existing is not None
                and bool(replace_existing) != bool(bound_preview.replace_existing)
            ):
                raise AutoCoreError(
                    code="IMPORT_OPTIONS_CHANGED",
                    message="Import replacement option changed after preview; run Preview import again before applying.",
                    status_code=409,
                    recoverable=True,
                )
            current_fp = compute_db_state_fingerprint(db)
            if not hmac.compare_digest(current_fp, bound_preview.db_state_fingerprint):
                raise AutoCoreError(
                    code="IMPORT_PREVIEW_STALE",
                    message="Database records changed after this import was previewed; run Preview import again.",
                    status_code=409,
                    recoverable=True,
                )
            claim = db.execute(
                update(ImportPreviewRecord)
                .where(
                    ImportPreviewRecord.id == bound_preview.id,
                    ImportPreviewRecord.session_scope == clean_scope,
                    ImportPreviewRecord.status == "pending",
                    ImportPreviewRecord.expires_at_utc > now_dt,
                )
                .values(status="consumed", consumed_at_utc=now_dt)
                .execution_options(synchronize_session="fetch")
            )
            if claim.rowcount != 1:
                raise AutoCoreError(
                    code="IMPORT_PREVIEW_ALREADY_USED",
                    message="Import preview was concurrently consumed or invalidated.",
                    status_code=409,
                    recoverable=True,
                )
            resolved_preview_id = bound_preview.id
        if bundle.preferences is not None:
            p_in = bundle.preferences
            tz = _validate_strict_timezone(p_in.timezone, "preferences")
            pref = db.get(InstallationPreference, "default")
            if pref is None:
                pref = InstallationPreference(
                    id="default",
                    timezone=str(tz),
                    preferred_language=p_in.preferred_language,
                    tts_enabled=p_in.tts_enabled,
                    text_scale=p_in.text_scale,
                    reduced_motion=p_in.reduced_motion,
                    demo_mode_enabled=p_in.demo_mode_enabled,
                    ui_language=p_in.ui_language,
                    input_language=p_in.input_language,
                    assisted_mode=p_in.assisted_mode,
                    onboarding_completed=p_in.onboarding_completed,
                    default_reminder_offset_minutes=p_in.default_reminder_offset_minutes,
                    default_event_duration_minutes=p_in.default_event_duration_minutes,
                    briefing_on_startup=p_in.briefing_on_startup,
                )
                db.add(pref)
                created["preferences"] += 1
            elif replace_existing:
                pref.timezone = str(tz)
                pref.preferred_language = p_in.preferred_language
                pref.tts_enabled = p_in.tts_enabled
                pref.text_scale = p_in.text_scale
                pref.reduced_motion = p_in.reduced_motion
                pref.demo_mode_enabled = p_in.demo_mode_enabled
                pref.ui_language = p_in.ui_language
                pref.input_language = p_in.input_language
                pref.assisted_mode = p_in.assisted_mode
                pref.onboarding_completed = p_in.onboarding_completed
                pref.default_reminder_offset_minutes = p_in.default_reminder_offset_minutes
                pref.default_event_duration_minutes = p_in.default_event_duration_minutes
                pref.briefing_on_startup = p_in.briefing_on_startup
                updated["preferences"] += 1
            else:
                skipped["preferences"] += 1

        for c in bundle.contacts:
            match = _match_existing_contact(db, c)
            clean_name = sanitize_single_line_text(c.name, 120)
            phone = normalize_phone(c.phone_e164) if c.phone_e164 else None
            email = validate_email_field(c.email) if c.email else None
            rel = sanitize_single_line_text(c.relationship_label, 64) if c.relationship_label else None
            aliases_json = serialize_aliases_payload(c.aliases, c.pronunciation_hint)
            if match is not None:
                if replace_existing:
                    match.name = clean_name
                    match.normalized_name = clean_name.lower()
                    match.phone_e164 = phone
                    match.email = email
                    match.relationship_label = rel
                    match.aliases_json = aliases_json
                    match.is_demo = c.is_demo
                    updated["contacts"] += 1
                else:
                    skipped["contacts"] += 1
            else:
                db.add(
                    Contact(
                        name=clean_name,
                        normalized_name=clean_name.lower(),
                        phone_e164=phone,
                        email=email,
                        relationship_label=rel,
                        aliases_json=aliases_json,
                        is_demo=c.is_demo,
                    )
                )
                created["contacts"] += 1

        event_id_map: dict[str, str] = {}
        for ev in bundle.calendar_events:
            match = _match_existing_event(db, ev)
            clean_title = sanitize_single_line_text(ev.title, 200)
            tz = _validate_strict_timezone(ev.timezone, f"calendar event '{ev.title}'")
            start_utc = _ensure_utc(ev.start_at_utc)
            end_utc = _ensure_utc(ev.end_at_utc)
            loc = sanitize_single_line_text(ev.location, 200) if ev.location else None
            desc_txt = sanitize_multiline_text(ev.description, 2000) if ev.description else None
            if match is not None:
                if ev.id:
                    event_id_map[ev.id] = match.id
                if replace_existing:
                    match.title = clean_title
                    match.start_at_utc = start_utc
                    match.end_at_utc = end_utc
                    match.timezone = str(tz)
                    match.location = loc
                    match.description = desc_txt
                    match.status = ev.status
                    updated["calendar_events"] += 1
                    replaced_target_ids.append(match.id)
                else:
                    skipped["calendar_events"] += 1
            else:
                new_ev = CalendarEvent(
                    title=clean_title,
                    start_at_utc=start_utc,
                    end_at_utc=end_utc,
                    timezone=str(tz),
                    location=loc,
                    description=desc_txt,
                    ics_uid=ev.ics_uid or f"{uuid4().hex}@autocore.local",
                    status=ev.status,
                )
                db.add(new_ev)
                db.flush()
                if ev.id:
                    event_id_map[ev.id] = new_ev.id
                created["calendar_events"] += 1

        task_id_map: dict[str, str] = {}
        for t in bundle.tasks:
            match = db.get(TaskItem, t.id) if t.id else None
            clean_title = sanitize_single_line_text(t.title, 200)
            desc_txt = sanitize_multiline_text(t.description, 2000) if t.description else None
            tz = _validate_strict_timezone(t.timezone, f"task '{t.title}'")
            due_utc = _ensure_utc(t.due_at_utc) if t.due_at_utc else None
            comp_utc = _ensure_utc(t.completed_at) if t.completed_at else None
            if match is not None:
                if t.id:
                    task_id_map[t.id] = match.id
                if replace_existing:
                    match.title = clean_title
                    match.description = desc_txt
                    match.due_at_utc = due_utc
                    match.timezone = str(tz)
                    match.status = t.status
                    match.completed_at = comp_utc
                    updated["tasks"] += 1
                    replaced_target_ids.append(match.id)
                else:
                    skipped["tasks"] += 1
            else:
                new_t = TaskItem(
                    title=clean_title,
                    description=desc_txt,
                    due_at_utc=due_utc,
                    timezone=str(tz),
                    status=t.status,
                    completed_at=comp_utc,
                )
                db.add(new_t)
                db.flush()
                if t.id:
                    task_id_map[t.id] = new_t.id
                created["tasks"] += 1

        for r in bundle.reminders:
            match = db.get(ReminderItem, r.id) if r.id else None
            clean_title = sanitize_single_line_text(r.title, 200)
            tz = _validate_strict_timezone(r.timezone, f"reminder '{r.title}'")
            remind_utc = _ensure_utc(r.remind_at_utc)
            deliv_utc = _ensure_utc(r.delivered_at) if r.delivered_at else None
            mapped_evt = event_id_map.get(r.linked_event_id) if r.linked_event_id else None
            if mapped_evt is None and r.linked_event_id and db.get(CalendarEvent, r.linked_event_id) is not None:
                mapped_evt = r.linked_event_id
            mapped_task = task_id_map.get(r.linked_task_id) if r.linked_task_id else None
            if mapped_task is None and r.linked_task_id and db.get(TaskItem, r.linked_task_id) is not None:
                mapped_task = r.linked_task_id

            if match is not None:
                if replace_existing:
                    match.title = clean_title
                    match.remind_at_utc = remind_utc
                    match.timezone = str(tz)
                    match.offset_minutes = r.offset_minutes
                    match.linked_event_id = mapped_evt
                    match.linked_task_id = mapped_task
                    match.status = r.status
                    match.delivered_at = deliv_utc
                    updated["reminders"] += 1
                    replaced_target_ids.append(match.id)
                else:
                    skipped["reminders"] += 1
            else:
                db.add(
                    ReminderItem(
                        title=clean_title,
                        remind_at_utc=remind_utc,
                        timezone=str(tz),
                        offset_minutes=r.offset_minutes,
                        linked_event_id=mapped_evt,
                        linked_task_id=mapped_task,
                        status=r.status,
                        delivered_at=deliv_utc,
                    )
                )
                created["reminders"] += 1

        for tpl in bundle.templates:
            match = _match_existing_template(db, tpl)
            clean_name, clean_cmd, lang, rule, interval, count = _validate_template_fields(
                name=tpl.name,
                command_text=tpl.command_text,
                preferred_language=tpl.preferred_language,
                recurrence_rule=tpl.recurrence_rule,
                recurrence_interval=tpl.recurrence_interval,
                recurrence_count=tpl.recurrence_count,
            )
            clean_desc = (sanitize_multiline_text(tpl.description, 1000) or None) if tpl.description else None
            if match is not None:
                if replace_existing:
                    match.name = clean_name
                    match.normalized_name = clean_name.lower()
                    match.description = clean_desc
                    match.command_text = clean_cmd
                    match.preferred_language = lang
                    match.recurrence_rule = rule
                    match.recurrence_interval = interval
                    match.recurrence_count = count
                    updated["templates"] += 1
                else:
                    skipped["templates"] += 1
            else:
                db.add(
                    CommandTemplate(
                        name=clean_name,
                        normalized_name=clean_name.lower(),
                        description=clean_desc,
                        command_text=clean_cmd,
                        preferred_language=lang,
                        recurrence_rule=rule,
                        recurrence_interval=interval,
                        recurrence_count=count,
                    )
                )
                created["templates"] += 1

        if replaced_target_ids:
            from app.services.confirmations import invalidate_undo_proposals_for_target

            for tid in replaced_target_ids:
                invalidate_undo_proposals_for_target(db, tid)

        db.flush()

    return {
        "schema_version": bundle.schema_version,
        "preview_id": resolved_preview_id,
        "preview_hash": preview_hash,
        "replace_existing": replace_existing,
        "created": created,
        "updated": updated,
        "skipped": skipped,
    }

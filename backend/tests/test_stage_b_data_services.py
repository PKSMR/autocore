from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from app.connectors.local_calendar import find_calendar_conflicts
from app.connectors.registry import get_connector_registry
from app.core.errors import NotFoundError, ValidationDomainError
from app.persistence.database import create_autocore_engine, transactional_session
from app.persistence.models import (
    ActionRecord,
    ApprovalRecord,
    CalendarEvent,
    CommandTemplate,
    CompensatingActionRecord,
    Contact,
    ConversationSession,
    ExecutionAttempt,
    InstallationPreference,
    Plan,
    ReminderItem,
    TaskItem,
)
from app.schemas.actions import (
    ActionStatus,
    ActionType,
    compute_params_hash,
    validate_action_params,
)
from app.schemas.api import ContactCreateRequest, ContactUpdateRequest
from app.services.briefing import build_daily_briefing
from app.services.contacts import (
    add_contact_alias,
    create_contact,
    delete_contact_alias,
    find_duplicate_aliases,
    get_contact_aliases,
    get_contact_pronunciation_hint,
    resolve_contact_by_query,
    set_contact_pronunciation_hint,
    to_contact_response,
    update_contact,
    update_contact_alias,
)
from app.services.portability import (
    MAX_IMPORT_BYTES,
    apply_import_json,
    export_entities_csv,
    export_user_data_json,
    preview_import_json,
    sanitize_csv_cell,
)
from app.services.retrieval import query_personal_data
from app.services.templates import (
    create_template,
    delete_template,
    get_template,
    list_templates,
    update_template,
)
from app.services.undo import execute_compensating_undo, list_eligible_undo_targets


def _alembic_cfg(db_url: str) -> Config:
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _make_session_factory(db_url: str):
    engine = create_autocore_engine(db_url)
    return engine, sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


# ---------------------------------------------------------------------------
# 1. Models & Alembic Migration 0002
# ---------------------------------------------------------------------------


def test_migration_0002_fresh_and_upgrade_with_existing_rows(tmp_path: Path):
    # A. Fresh DB upgrade to head + downgrade + re-upgrade
    fresh_url = f"sqlite:///{(tmp_path / 'fresh.db').as_posix()}"
    cfg_fresh = _alembic_cfg(fresh_url)
    command.upgrade(cfg_fresh, "head")

    eng_fresh = create_engine(fresh_url)
    try:
        insp = inspect(eng_fresh)
        tables = set(insp.get_table_names())
        assert "command_templates" in tables
        assert "compensating_actions" in tables
        pref_cols = {c["name"] for c in insp.get_columns("installation_preferences")}
        for expected_col in {
            "ui_language",
            "input_language",
            "assisted_mode",
            "onboarding_completed",
            "default_reminder_offset_minutes",
            "default_event_duration_minutes",
            "briefing_on_startup",
        }:
            assert expected_col in pref_cols
        cal_cols = {c["name"] for c in insp.get_columns("calendar_events")}
        assert "status" in cal_cols
    finally:
        eng_fresh.dispose()

    command.downgrade(cfg_fresh, "0001_initial")
    eng_down = create_engine(fresh_url)
    try:
        insp_down = inspect(eng_down)
        assert "command_templates" not in insp_down.get_table_names()
        assert "compensating_actions" not in insp_down.get_table_names()
        assert "status" not in {c["name"] for c in insp_down.get_columns("calendar_events")}
        assert "ui_language" not in {c["name"] for c in insp_down.get_columns("installation_preferences")}
    finally:
        eng_down.dispose()

    command.upgrade(cfg_fresh, "head")

    # B. Upgrade from 0001_initial DB that already contains rows
    existing_url = f"sqlite:///{(tmp_path / 'existing_0001.db').as_posix()}"
    cfg_existing = _alembic_cfg(existing_url)
    command.upgrade(cfg_existing, "0001_initial")

    eng_old = create_engine(existing_url)
    now_str = datetime.now(timezone.utc).isoformat()
    with eng_old.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO installation_preferences "
                "(id, timezone, preferred_language, tts_enabled, text_scale, reduced_motion, demo_mode_enabled, updated_at) "
                "VALUES ('default', 'Asia/Kolkata', 'hi', 1, 'large', 0, 1, :now)"
            ),
            {"now": now_str},
        )
        conn.execute(
            text(
                "INSERT INTO calendar_events "
                "(id, title, start_at_utc, end_at_utc, timezone, ics_uid, created_at, updated_at) "
                "VALUES ('evt_old1', 'Existing Clinic', :s, :e, 'Asia/Kolkata', 'uid-old@autocore.local', :now, :now)"
            ),
            {"s": now_str, "e": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(), "now": now_str},
        )
    eng_old.dispose()

    command.upgrade(cfg_existing, "head")

    eng_new, SessionLocal = _make_session_factory(existing_url)
    try:
        with SessionLocal() as db:
            pref = db.get(InstallationPreference, "default")
            assert pref is not None
            assert pref.preferred_language == "hi"
            assert pref.text_scale == "large"
            assert pref.ui_language == "en"
            assert pref.input_language == "auto"
            assert pref.assisted_mode is False
            assert pref.onboarding_completed is False
            assert pref.default_reminder_offset_minutes is None
            assert pref.default_event_duration_minutes == 60
            assert pref.briefing_on_startup is False

            ev = db.get(CalendarEvent, "evt_old1")
            assert ev is not None
            assert ev.title == "Existing Clinic"
            assert ev.status == "confirmed"
    finally:
        eng_new.dispose()


# ---------------------------------------------------------------------------
# 2. Record-Edit Action Types, Connectors, & Calendar Conflict Detection
# ---------------------------------------------------------------------------


def test_new_action_params_validation_and_connectors(tmp_path: Path):
    db_url = f"sqlite:///{(tmp_path / 'connectors.db').as_posix()}"
    command.upgrade(_alembic_cfg(db_url), "head")
    engine, SessionLocal = _make_session_factory(db_url)

    # Strict schema checks
    with pytest.raises(ValidationError):
        validate_action_params(ActionType.TASK_RENAME, {"task_id": "t1", "new_title": "X", "extra": 1})
    with pytest.raises(ValidationError):
        validate_action_params(
            ActionType.CALENDAR_RESCHEDULE,
            {
                "event_id": "e1",
                "new_start_at_utc": "2026-12-01T10:00:00Z",
                "new_end_at_utc": "2026-12-01T09:00:00Z",
            },
        )

    registry = get_connector_registry()
    supported = set(registry.list_supported_action_types())
    for atype in (
        ActionType.TASK_REOPEN.value,
        ActionType.TASK_RENAME.value,
        ActionType.CALENDAR_RESCHEDULE.value,
        ActionType.REMINDER_RESCHEDULE.value,
        ActionType.REMINDER_CANCEL.value,
    ):
        assert atype in supported
        assert registry.get_for_action_type(atype) is not None

    try:
        with SessionLocal() as db:
            with transactional_session(db):
                t = TaskItem(title="Buy medicines", status="completed", completed_at=datetime.now(timezone.utc))
                db.add(t)
                db.flush()

                # Task reopen
                res_reopen = registry.get_for_action_type(ActionType.TASK_REOPEN).execute(  # type: ignore[union-attr]
                    db, "act_reopen", "pln_1", {"task_title_query": "medicines"}, {}
                )
                assert res_reopen.final_status == ActionStatus.COMPLETED
                assert t.status == "pending"
                assert t.completed_at is None

                # Task rename
                res_rename = registry.get_for_action_type(ActionType.TASK_RENAME).execute(  # type: ignore[union-attr]
                    db, "act_rename", "pln_1", {"task_id": t.id, "new_title": "Buy vitamin D"}, {}
                )
                assert res_rename.final_status == ActionStatus.COMPLETED
                assert t.title == "Buy vitamin D"

                # Calendar conflict detection (naive + aware, adjacent non-overlap, cancelled ignored)
                ev1 = CalendarEvent(
                    title="Morning Standup",
                    start_at_utc=datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc),
                    end_at_utc=datetime(2026, 12, 5, 11, 0, tzinfo=timezone.utc),
                    ics_uid="ev1@autocore.local",
                    status="confirmed",
                )
                ev_cancelled = CalendarEvent(
                    title="Cancelled Sync",
                    start_at_utc=datetime(2026, 12, 5, 10, 30, tzinfo=timezone.utc),
                    end_at_utc=datetime(2026, 12, 5, 11, 30, tzinfo=timezone.utc),
                    ics_uid="ev_cancel@autocore.local",
                    status="cancelled",
                )
                ev_other = CalendarEvent(
                    title="Doctor Visit",
                    start_at_utc=datetime(2026, 12, 5, 14, 0, tzinfo=timezone.utc),
                    end_at_utc=datetime(2026, 12, 5, 15, 0, tzinfo=timezone.utc),
                    ics_uid="ev2@autocore.local",
                    status="confirmed",
                )
                db.add_all([ev1, ev_cancelled, ev_other])
                db.flush()

                # Adjacent [11:00, 12:00) must NOT conflict with [10:00, 11:00)
                adj = find_calendar_conflicts(
                    db,
                    datetime(2026, 12, 5, 11, 0),  # naive UTC
                    datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc),
                )
                assert adj == []

                # Overlapping [10:30, 11:30) conflicts with ev1 only (ignores ev_cancelled)
                overlaps = find_calendar_conflicts(
                    db,
                    datetime(2026, 12, 5, 10, 30, tzinfo=timezone.utc),
                    datetime(2026, 12, 5, 11, 30, tzinfo=timezone.utc),
                )
                assert [c.id for c in overlaps] == [ev1.id]

                # Linked reminder + reschedule event into conflict with ev1
                rem = ReminderItem(
                    linked_event_id=ev_other.id,
                    title="Doctor reminder",
                    remind_at_utc=datetime(2026, 12, 5, 13, 0, tzinfo=timezone.utc),
                    offset_minutes=60,
                    status="scheduled",
                )
                db.add(rem)
                db.flush()

                res_resched = registry.get_for_action_type(ActionType.CALENDAR_RESCHEDULE).execute(  # type: ignore[union-attr]
                    db,
                    "act_cal_resched",
                    "pln_1",
                    {
                        "event_id": ev_other.id,
                        "new_start_at_utc": "2026-12-05T10:30:00+00:00",
                    },
                    {},
                )
                assert res_resched.final_status == ActionStatus.COMPLETED
                assert len(res_resched.payload["conflicts"]) == 1
                assert res_resched.payload["conflicts"][0]["event_id"] == ev1.id
                # Linked reminder shifted with event preserving 60-min offset
                assert rem.remind_at_utc.replace(tzinfo=timezone.utc) == datetime(2026, 12, 5, 9, 30, tzinfo=timezone.utc)

                # Reminder reschedule + cancel
                res_rem_resched = registry.get_for_action_type(ActionType.REMINDER_RESCHEDULE).execute(  # type: ignore[union-attr]
                    db,
                    "act_rem_resched",
                    "pln_1",
                    {
                        "reminder_id": rem.id,
                        "new_remind_at_utc": "2026-12-05T09:00:00+00:00",
                    },
                    {},
                )
                assert res_rem_resched.final_status == ActionStatus.COMPLETED
                assert rem.remind_at_utc.replace(tzinfo=timezone.utc) == datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)

                res_rem_cancel = registry.get_for_action_type(ActionType.REMINDER_CANCEL).execute(  # type: ignore[union-attr]
                    db,
                    "act_rem_cancel",
                    "pln_1",
                    {"reminder_title_query": "Doctor"},
                    {},
                )
                assert res_rem_cancel.final_status == ActionStatus.COMPLETED
                assert rem.status == "cancelled"
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# 3. Contact Aliases & Pronunciation Hints
# ---------------------------------------------------------------------------


def test_contact_aliases_duplicates_hindi_roman_and_pronunciation_hint(tmp_path: Path):
    db_url = f"sqlite:///{(tmp_path / 'contacts.db').as_posix()}"
    command.upgrade(_alembic_cfg(db_url), "head")
    engine, SessionLocal = _make_session_factory(db_url)
    try:
        with SessionLocal() as db:
            with transactional_session(db):
                c1 = create_contact(
                    db,
                    ContactCreateRequest(
                        name="Sunita Verma",
                        phone="+919800000201",
                        relationship_label="mom",
                        aliases=["Maa"],
                    ),
                )
                c2 = create_contact(
                    db,
                    ContactCreateRequest(
                        name="Dr. Meera Nair",
                        phone="+919800000202",
                        relationship_label="doctor",
                        aliases=["Clinic"],
                    ),
                )

                add_contact_alias(db, c1.id, "Mummy")
                assert get_contact_aliases(c1) == ["Maa", "Mummy"]

                # Duplicate alias across contacts rejected
                dups = find_duplicate_aliases(db, ["mummy"], exclude_contact_id=c2.id)
                assert len(dups) == 1
                assert dups[0]["conflicting_contact_id"] == c1.id
                with pytest.raises(ValidationDomainError):
                    add_contact_alias(db, c2.id, "Mummy")

                # Edit & delete alias
                update_contact_alias(db, c1.id, "Mummy", "Amma")
                assert "Amma" in get_contact_aliases(c1)
                delete_contact_alias(db, c1.id, "Amma")
                assert get_contact_aliases(c1) == ["Maa"]

                # Pronunciation hint preserved across update_contact and compatible with ContactResponse
                set_contact_pronunciation_hint(db, c2.id, "Meera Nayar")
                assert get_contact_pronunciation_hint(c2) == "Meera Nayar"
                update_contact(db, c2.id, ContactUpdateRequest(aliases=["Clinic", "Physician"]))
                assert get_contact_pronunciation_hint(c2) == "Meera Nayar"
                resp = to_contact_response(c2)
                assert resp.aliases == ["Clinic", "Physician"]

                # Hindi / Roman alternate spellings resolve accurately
                assert resolve_contact_by_query(db, "माँ").selected.id == c1.id  # type: ignore[union-attr]
                assert resolve_contact_by_query(db, "daktar").selected.id == c2.id  # type: ignore[union-attr]
                assert resolve_contact_by_query(db, "Meera Nayar").selected.id == c2.id  # type: ignore[union-attr]
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# 4. Retrieval & Daily Briefing
# ---------------------------------------------------------------------------


def test_retrieval_and_daily_briefing(tmp_path: Path):
    db_url = f"sqlite:///{(tmp_path / 'retrieval.db').as_posix()}"
    command.upgrade(_alembic_cfg(db_url), "head")
    engine, SessionLocal = _make_session_factory(db_url)
    # Reference: 2026-12-10 04:30 UTC == 2026-12-10 10:00 IST
    ref_now = datetime(2026, 12, 10, 4, 30, tzinfo=timezone.utc)
    try:
        with SessionLocal() as db:
            with transactional_session(db):
                # Empty state -> zero fabrication
                empty_cal = query_personal_data(db, "calendar", "today", timezone_name="Asia/Kolkata", reference_now_utc=ref_now)
                assert empty_cal["total_count"] == 0
                assert empty_cal["items"] == []
                assert "No calendar events" in empty_cal["summary_en"]

                empty_brief = build_daily_briefing(db, "Asia/Kolkata", "hi", reference_now_utc=ref_now)
                assert empty_brief["counts"]["appointments_today"] == 0
                assert "खाली" in empty_brief["summary"]

                # Seed data across today, tomorrow, overdue, and cancelled
                ev_today = CalendarEvent(
                    title="Cardiology Checkup",
                    start_at_utc=datetime(2026, 12, 10, 6, 30, tzinfo=timezone.utc),  # 12:00 IST today
                    end_at_utc=datetime(2026, 12, 10, 7, 30, tzinfo=timezone.utc),
                    ics_uid="b1@autocore.local",
                    status="confirmed",
                )
                ev_cancelled = CalendarEvent(
                    title="Cancelled Yoga",
                    start_at_utc=datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc),
                    end_at_utc=datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc),
                    ics_uid="b2@autocore.local",
                    status="cancelled",
                )
                ev_tomorrow = CalendarEvent(
                    title="Dentist Appointment",
                    start_at_utc=datetime(2026, 12, 11, 5, 30, tzinfo=timezone.utc),  # 11:00 IST tomorrow
                    end_at_utc=datetime(2026, 12, 11, 6, 30, tzinfo=timezone.utc),
                    ics_uid="b3@autocore.local",
                    status="confirmed",
                )
                t_overdue = TaskItem(
                    title="Pay electricity bill",
                    due_at_utc=datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc),
                    status="pending",
                )
                t_today = TaskItem(
                    title="Submit lab report",
                    due_at_utc=datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc),
                    status="pending",
                )
                r_overdue = ReminderItem(
                    title="Take morning pill",
                    remind_at_utc=datetime(2026, 12, 10, 3, 30, tzinfo=timezone.utc),
                    status="scheduled",
                )
                r_upcoming = ReminderItem(
                    title="Leave for clinic",
                    remind_at_utc=datetime(2026, 12, 10, 6, 0, tzinfo=timezone.utc),
                    status="scheduled",
                )
                db.add_all([ev_today, ev_cancelled, ev_tomorrow, t_overdue, t_today, r_overdue, r_upcoming])
                db.flush()

                res_today = query_personal_data(db, "calendar", "today", timezone_name="Asia/Kolkata", reference_now_utc=ref_now)
                assert [i["title"] for i in res_today["items"]] == ["Cardiology Checkup"]

                res_search = query_personal_data(db, "calendar", "all", search_text="Dentist", timezone_name="Asia/Kolkata", reference_now_utc=ref_now)
                assert [i["title"] for i in res_search["items"]] == ["Dentist Appointment"]

                res_overdue = query_personal_data(db, "tasks", "overdue", timezone_name="Asia/Kolkata", reference_now_utc=ref_now)
                assert [i["title"] for i in res_overdue["items"]] == ["Pay electricity bill"]

                brief = build_daily_briefing(db, "Asia/Kolkata", "en", reference_now_utc=ref_now)
                assert brief["counts"] == {
                    "appointments_today": 1,
                    "due_tasks": 2,
                    "overdue_tasks": 1,
                    "reminders": 2,
                    "overdue_reminders": 1,
                }
                assert brief["next_upcoming_event"]["id"] == ev_today.id
                assert len({i["id"] for i in brief["due_tasks"]}) == 2
                assert brief["summary_en"] and brief["summary_hi"]
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# 5. Command Templates
# ---------------------------------------------------------------------------


def test_command_templates_crud_and_validations(tmp_path: Path):
    db_url = f"sqlite:///{(tmp_path / 'templates.db').as_posix()}"
    command.upgrade(_alembic_cfg(db_url), "head")
    engine, SessionLocal = _make_session_factory(db_url)
    try:
        with SessionLocal() as db:
            with transactional_session(db):
                tpl = create_template(
                    db,
                    name="Morning Medicine",
                    command_text="Remind me at 8 AM to take medicine",
                    description="Daily morning health check",
                    preferred_language="en",
                    recurrence_rule="daily",
                    recurrence_interval=1,
                    recurrence_count=30,
                )
                assert tpl.id.startswith("tpl_")
                assert len(list_templates(db)) == 1
                assert get_template(db, tpl.id).name == "Morning Medicine"

                # Duplicate normalized name rejected
                with pytest.raises(ValidationDomainError):
                    create_template(db, name="  morning medicine ", command_text="Add task check")

                # Recursive template invocation rejected
                with pytest.raises(ValidationDomainError):
                    create_template(db, name="Loop", command_text="run template Morning Medicine")
                with pytest.raises(ValidationDomainError):
                    create_template(db, name="Self", command_text="execute Self again")

                # Bounded recurrence validation
                with pytest.raises(ValidationDomainError):
                    create_template(db, name="BadCount", command_text="Add task X", recurrence_rule="daily", recurrence_count=999)
                with pytest.raises(ValidationDomainError):
                    create_template(db, name="NoneWithCount", command_text="Add task X", recurrence_rule="none", recurrence_count=5)

                updated = update_template(db, tpl.id, name="Evening Medicine", recurrence_rule="weekly", recurrence_interval=2)
                assert updated.normalized_name == "evening medicine"
                assert updated.recurrence_rule == "weekly"
                assert updated.recurrence_interval == 2

                delete_template(db, tpl.id)
                assert list_templates(db) == []
                with pytest.raises(NotFoundError):
                    get_template(db, tpl.id)
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# 6. Bounded Compensating Undo
# ---------------------------------------------------------------------------


def _seed_completed_action(
    db,
    session_id: str,
    action_type: str,
    params: dict,
    external_ref: str | None,
    payload: dict | None = None,
    status: str = ActionStatus.COMPLETED.value,
) -> ActionRecord:
    plan = Plan(
        session_id=session_id,
        source_transcript=f"test {action_type}",
        summary=f"test {action_type}",
    )
    db.add(plan)
    db.flush()
    act = ActionRecord(
        plan_id=plan.id,
        plan_version=1,
        action_type=action_type,
        execution_order=0,
        params_json=json.dumps(params),
        params_hash=compute_params_hash(action_type, params),
        required_capability="local",
        required_permission="local.write",
        status=status,
        idempotency_key=f"idem_{plan.id}_{action_type}",
        execution_attempts=1,
        external_ref=external_ref,
        human_title=f"Title {action_type}",
        human_description=f"Desc {action_type}",
        result_payload_json=json.dumps(payload) if payload else None,
    )
    db.add(act)
    db.flush()
    db.add(
        ApprovalRecord(
            plan_id=plan.id,
            action_id=act.id,
            plan_version=1,
            params_hash=act.params_hash,
            decision="approved",
        )
    )
    db.add(
        ExecutionAttempt(
            action_id=act.id,
            plan_version=1,
            attempt_number=1,
            idempotency_key=act.idempotency_key,
            status="succeeded" if status == ActionStatus.COMPLETED.value else status,
            external_ref=external_ref,
        )
    )
    db.flush()
    return act


def test_bounded_compensating_undo(tmp_path: Path):
    db_url = f"sqlite:///{(tmp_path / 'undo.db').as_posix()}"
    command.upgrade(_alembic_cfg(db_url), "head")
    engine, SessionLocal = _make_session_factory(db_url)
    try:
        with SessionLocal() as db:
            with transactional_session(db):
                sess = ConversationSession(title="Undo test")
                db.add(sess)
                db.flush()

                # 1. task_create -> undo cancels pending unmodified task & is idempotent
                t1 = TaskItem(title="Call plumber", status="pending")
                db.add(t1)
                db.flush()
                act_t1 = _seed_completed_action(
                    db, sess.id, ActionType.TASK_CREATE.value, {"title": "Call plumber"}, t1.id, {"task_id": t1.id, "title": "Call plumber"}
                )

                # 2. task_create modified after creation -> rejected for intervening edit
                t2 = TaskItem(title="Original title", status="pending")
                db.add(t2)
                db.flush()
                act_t2 = _seed_completed_action(
                    db, sess.id, ActionType.TASK_CREATE.value, {"title": "Original title"}, t2.id, {"task_id": t2.id, "title": "Original title"}
                )
                t2.title = "Edited manually"
                db.flush()

                # 3. reminder_create -> undo cancels scheduled reminder
                r1 = ReminderItem(
                    title="Drink water",
                    remind_at_utc=datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc),
                    status="scheduled",
                )
                db.add(r1)
                db.flush()
                act_r1 = _seed_completed_action(
                    db, sess.id, ActionType.REMINDER_CREATE.value, {"title": "Drink water"}, r1.id, {"reminder_id": r1.id}
                )

                # 4. calendar_create_event with linked scheduled reminder -> blocked unless explicitly handled
                ev1 = CalendarEvent(
                    title="Physio",
                    start_at_utc=datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc),
                    end_at_utc=datetime(2026, 12, 12, 11, 0, tzinfo=timezone.utc),
                    ics_uid="undo-ev1@autocore.local",
                    status="confirmed",
                )
                db.add(ev1)
                db.flush()
                r_linked = ReminderItem(
                    linked_event_id=ev1.id,
                    title="Physio reminder",
                    remind_at_utc=datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc),
                    status="scheduled",
                )
                db.add(r_linked)
                db.flush()
                act_ev1 = _seed_completed_action(
                    db, sess.id, ActionType.CALENDAR_CREATE_EVENT.value, {"title": "Physio"}, ev1.id, {"event_id": ev1.id}
                )

                # 5. task_complete -> reverts to pending
                t_done = TaskItem(title="File taxes", status="completed", completed_at=datetime.now(timezone.utc))
                db.add(t_done)
                db.flush()
                act_done = _seed_completed_action(
                    db, sess.id, ActionType.TASK_COMPLETE.value, {"task_id": t_done.id}, t_done.id, {"task_id": t_done.id}
                )

                # 6. Non-reversible actions + unknown_outcome
                act_wa = _seed_completed_action(
                    db, sess.id, ActionType.WHATSAPP_PREPARE.value, {"recipient_query": "Aman", "message": "Hi"}, "drf_1", status=ActionStatus.AWAITING_USER_ACTION.value
                )
                act_em = _seed_completed_action(
                    db, sess.id, ActionType.EMAIL_DRAFT.value, {"recipient_query": "Aman", "subject": "S", "body": "B"}, "drf_2", status=ActionStatus.AWAITING_USER_ACTION.value
                )
                act_ics = _seed_completed_action(
                    db, sess.id, ActionType.CALENDAR_EXPORT_ICS.value, {"event_id": ev1.id}, ev1.id, status=ActionStatus.AWAITING_USER_ACTION.value
                )
                act_unk = _seed_completed_action(
                    db, sess.id, ActionType.TASK_CREATE.value, {"title": "Uncertain"}, None, status=ActionStatus.UNKNOWN_OUTCOME.value
                )

                eligible = list_eligible_undo_targets(db)
                eligible_ids = {item["action_id"] for item in eligible}
                assert act_t1.id in eligible_ids
                assert act_r1.id in eligible_ids
                assert act_done.id in eligible_ids
                assert act_t2.id not in eligible_ids
                assert act_ev1.id not in eligible_ids  # blocked by r_linked

                # Execute undo on task_create + verify idempotency + history preservation
                u1 = execute_compensating_undo(db, act_t1.id, expected_target_updated_at=t1.updated_at)
                assert u1["status"] == "completed"
                assert t1.status == "cancelled"
                u1_again = execute_compensating_undo(db, act_t1.id)
                assert u1_again["status"] == "already_reverted"
                assert u1_again["already_reverted"] is True
                assert db.get(ActionRecord, act_t1.id).status == ActionStatus.COMPLETED.value  # type: ignore[union-attr]

                # Intervening edit rejected
                u2 = execute_compensating_undo(db, act_t2.id)
                assert u2["status"] == "rejected"
                assert u2["reason_code"] == "INTERVENING_EDIT"
                assert t2.status == "pending"

                # Reminder undo
                u_r1 = execute_compensating_undo(db, act_r1.id)
                assert u_r1["status"] == "completed"
                assert r1.status == "cancelled"

                # Calendar event undo blocked by active linked reminder, succeeds when explicitly handled
                u_ev_blocked = execute_compensating_undo(db, act_ev1.id)
                assert u_ev_blocked["status"] == "rejected"
                assert u_ev_blocked["reason_code"] == "LINKED_ACTIVE_REMINDERS"
                assert ev1.status == "confirmed"
                u_ev_ok = execute_compensating_undo(db, act_ev1.id, cancel_linked_reminders=True)
                assert u_ev_ok["status"] == "completed"
                assert ev1.status == "cancelled"
                assert r_linked.status == "cancelled"

                # Task completion undo
                u_done = execute_compensating_undo(db, act_done.id)
                assert u_done["status"] == "completed"
                assert t_done.status == "pending"
                assert t_done.completed_at is None

                # Non-reversible honest explanations
                for non_rev_act, expected_substr in (
                    (act_wa, "WhatsApp"),
                    (act_em, "Email"),
                    (act_ics, ".ics"),
                    (act_unk, "unknown execution outcome"),
                ):
                    res = execute_compensating_undo(db, non_rev_act.id)
                    assert res["status"] == "rejected"
                    assert res["reversible"] is False
                    assert expected_substr.lower() in res["explanation"].lower()

                assert len(list(db.scalars(select_all := __import__("sqlalchemy").select(CompensatingActionRecord)).all())) > 0
                assert len(list(db.scalars(__import__("sqlalchemy").select(ExecutionAttempt)).all())) == 9
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# 7. Data Portability (JSON Export/Import + CSV Formula Sanitization)
# ---------------------------------------------------------------------------


def test_data_portability_export_csv_and_import(tmp_path: Path):
    db_src_url = f"sqlite:///{(tmp_path / 'src.db').as_posix()}"
    db_dst_url = f"sqlite:///{(tmp_path / 'dst.db').as_posix()}"
    command.upgrade(_alembic_cfg(db_src_url), "head")
    command.upgrade(_alembic_cfg(db_dst_url), "head")
    eng_src, SrcSession = _make_session_factory(db_src_url)
    eng_dst, DstSession = _make_session_factory(db_dst_url)

    try:
        with SrcSession() as db:
            with transactional_session(db):
                db.add(
                    InstallationPreference(
                        id="default",
                        timezone="Asia/Kolkata",
                        preferred_language="hi",
                        ui_language="hi",
                        assisted_mode=True,
                        onboarding_completed=True,
                    )
                )
                c = create_contact(
                    db,
                    ContactCreateRequest(
                        name="=cmd|' /C calc'!A0",
                        phone="+919800000301",
                        email="formula@example.com",
                        aliases=["test"],
                    ),
                )
                set_contact_pronunciation_hint(db, c.id, "Cmd Contact")
                t = TaskItem(title="+SUM(A1:A2)", description="-1+1", status="pending")
                ev = CalendarEvent(
                    title="@AttackEvent",
                    start_at_utc=datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc),
                    end_at_utc=datetime(2026, 12, 20, 11, 0, tzinfo=timezone.utc),
                    ics_uid="port-ev1@autocore.local",
                    status="confirmed",
                )
                db.add_all([t, ev])
                db.flush()
                db.add(
                    ReminderItem(
                        linked_event_id=ev.id,
                        title="\tTabInject",
                        remind_at_utc=datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc),
                        offset_minutes=60,
                        status="scheduled",
                    )
                )
                create_template(db, name="Morning Brief", command_text="Show my schedule today")

            exported = export_user_data_json(db)
            assert exported["schema_version"] == "1.0"
            assert exported["preferences"]["ui_language"] == "hi"
            assert len(exported["contacts"]) == 1
            assert exported["contacts"][0]["pronunciation_hint"] == "Cmd Contact"
            assert len(exported["tasks"]) == 1
            assert len(exported["calendar_events"]) == 1
            assert len(exported["reminders"]) == 1
            assert len(exported["templates"]) == 1
            exported_str = json.dumps(exported)
            assert "demo_access_token" not in exported_str

            # CSV formula injection & RFC 4180 CRLF checks
            assert sanitize_csv_cell("=1+1") == "'=1+1"
            assert sanitize_csv_cell("+919800000301") == "'+919800000301"
            assert sanitize_csv_cell("-cmd") == "'-cmd"
            assert sanitize_csv_cell("@SUM") == "'@SUM"
            assert sanitize_csv_cell("\tbad") == "'\tbad"
            assert sanitize_csv_cell("\rbad") == "'\rbad"

            csv_contacts = export_entities_csv(db, "contacts")
            assert "\r\n" in csv_contacts
            rows = list(csv.reader(io.StringIO(csv_contacts)))
            assert rows[1][1].startswith("'=")
            assert rows[1][2].startswith("'+91")

        # Import into destination DB
        with DstSession() as dst:
            # Oversized / invalid schema checks
            with pytest.raises(ValidationDomainError):
                preview_import_json(dst, "x" * (MAX_IMPORT_BYTES + 10))
            with pytest.raises(ValidationDomainError):
                preview_import_json(dst, {"schema_version": "9.9", "contacts": []})

            # Seed one conflicting contact & template in dst
            with transactional_session(dst):
                create_contact(
                    dst,
                    ContactCreateRequest(name="=cmd|' /C calc'!A0", phone="+919800000999"),
                )
                create_template(dst, name="Morning Brief", command_text="Old command")

            prev = preview_import_json(dst, exported)
            assert prev["valid"] is True
            assert prev["counts"]["contacts"]["duplicates"] == 1
            assert prev["counts"]["templates"]["duplicates"] == 1
            assert prev["counts"]["calendar_events"]["new"] == 1

            # Apply with replace_existing=False -> skips duplicates, creates new
            res_skip = apply_import_json(dst, exported, replace_existing=False)
            assert res_skip["skipped"]["contacts"] == 1
            assert res_skip["skipped"]["templates"] == 1
            assert res_skip["created"]["calendar_events"] == 1
            assert res_skip["created"]["reminders"] == 1
            assert dst.scalars(__import__("sqlalchemy").select(Plan)).first() is None  # never creates/executes plans

            # Apply with replace_existing=True -> updates existing duplicates cleanly
            res_replace = apply_import_json(dst, exported, replace_existing=True)
            assert res_replace["updated"]["contacts"] == 1
            assert res_replace["updated"]["templates"] == 1
            assert res_replace["updated"]["preferences"] == 1
            assert dst.get(InstallationPreference, "default").ui_language == "hi"  # type: ignore[union-attr]
            assert dst.scalars(__import__("sqlalchemy").select(CommandTemplate)).first().command_text == "Show my schedule today"  # type: ignore[union-attr]
    finally:
        eng_src.dispose()
        eng_dst.dispose()

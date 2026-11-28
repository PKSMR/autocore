from __future__ import annotations

import contextlib
import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.connectors.local_calendar import (
    LocalCalendarConnector,
    LocalCalendarExportConnector,
    _escape_ics_text,
    _fold_ics_line,
    _format_ics_utc,
    generate_ics_content,
)
from app.connectors.registry import get_connector_registry
from app.core.config import Settings
from app.core.errors import ValidationDomainError
from app.main import create_app, run_alembic_migrations
from app.orchestration.engine import execute_plan, reconcile_interrupted_executions, record_plan_approvals, retry_failed_action
from app.persistence.database import (
    dispose_engine,
    get_engine,
    get_session_factory,
    init_engine,
    transactional_session,
)
from app.persistence.models import (
    ActionRecord,
    ApprovalRecord,
    CalendarEvent,
    ConversationSession,
    ExecutionAttempt,
    Plan,
)
from app.planning.engine import create_plan_from_intelligence
from app.policy.engine import has_valid_approval
from app.schemas.actions import ActionStatus, ActionType
from app.schemas.intelligence import IntelligenceOutput, ProposedActionSpec

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKUP_SCRIPT = REPO_ROOT / "scripts" / "backup_db.py"


def _unfold_ics(ics_text: str) -> list[str]:
    assert "\r\n" in ics_text
    assert ics_text.endswith("\r\n")
    # Every line separator must strictly be CRLF (no bare LF or bare CR)
    stripped_crlf = ics_text.replace("\r\n", "")
    assert "\n" not in stripped_crlf
    assert "\r" not in stripped_crlf
    raw_lines = ics_text.split("\r\n")[:-1]
    for raw_line in raw_lines:
        assert len(raw_line.encode("utf-8")) <= 75, f"Line exceeded 75 octets: {raw_line!r}"
    unfolded = ics_text.replace("\r\n ", "").replace("\r\n\t", "")
    return unfolded.split("\r\n")[:-1]


@pytest.mark.unit
@pytest.mark.parametrize(
    "dt_input,expected_ics",
    [
        # Naive DB UTC datetimes must be treated as UTC (never shifted by OS local timezone)
        (datetime(2026, 11, 28, 4, 30, 0), "20261128T043000Z"),
        (datetime(2026, 11, 28, 0, 0, 0), "20261128T000000Z"),
        (datetime(2026, 11, 28, 12, 0, 0), "20261128T120000Z"),
        # Aware UTC
        (datetime(2026, 11, 28, 10, 0, 0, tzinfo=timezone.utc), "20261128T100000Z"),
        # Asia/Kolkata (+05:30): midnight & noon
        (datetime(2026, 11, 28, 0, 0, 0, tzinfo=ZoneInfo("Asia/Kolkata")), "20261127T183000Z"),
        (datetime(2026, 11, 28, 12, 0, 0, tzinfo=ZoneInfo("Asia/Kolkata")), "20261128T063000Z"),
        (datetime(2026, 11, 28, 10, 0, 0, tzinfo=ZoneInfo("Asia/Kolkata")), "20261128T043000Z"),
        # America/New_York EST (-05:00) & EDT (-04:00)
        (datetime(2026, 1, 15, 0, 0, 0, tzinfo=ZoneInfo("America/New_York")), "20260115T050000Z"),
        (datetime(2026, 1, 15, 12, 0, 0, tzinfo=ZoneInfo("America/New_York")), "20260115T170000Z"),
        (datetime(2026, 7, 15, 12, 0, 0, tzinfo=ZoneInfo("America/New_York")), "20260715T160000Z"),
        # DST spring-forward boundary in America/New_York (2026-03-08 02:00 jumps to 03:00 EDT)
        (datetime(2026, 3, 8, 1, 30, 0, tzinfo=ZoneInfo("America/New_York")), "20260308T063000Z"),
        (datetime(2026, 3, 8, 3, 30, 0, tzinfo=ZoneInfo("America/New_York")), "20260308T073000Z"),
        # DST fall-back fold in America/New_York (2026-11-01 01:30 occurs twice: EDT then EST)
        (datetime(2026, 11, 1, 1, 30, 0, tzinfo=ZoneInfo("America/New_York"), fold=0), "20261101T053000Z"),
        (datetime(2026, 11, 1, 1, 30, 0, tzinfo=ZoneInfo("America/New_York"), fold=1), "20261101T063000Z"),
    ],
)
def test_format_ics_utc_handles_naive_and_aware_timezones_and_dst(dt_input: datetime, expected_ics: str):
    assert _format_ics_utc(dt_input) == expected_ics


@pytest.mark.unit
def test_rfc5545_folding_escaping_unicode_and_injection_prevention():
    long_unicode_title = "डॉक्टर अपॉइंटमेंट — Review; Bob, Alice\\Team 📅 " * 5
    injected_desc = "Line1\r\nATTENDEE:mailto:attacker@evil.example\r\nBEGIN:VALARM\nACTION:EMAIL\nLine2; x, y\\z"
    injected_uid = "stable-123\r\nATTENDEE:mailto:evil@evil.example\n@autocore.local"

    ev = CalendarEvent(
        id="evt_test123",
        title=long_unicode_title,
        start_at_utc=datetime(2026, 3, 8, 6, 30, 0),  # naive UTC
        end_at_utc=datetime(2026, 3, 8, 7, 30, 0),
        timezone="America/New_York",
        location="Room 101; Wing A, Floor\\2\r\nX-INJECT:bad",
        description=injected_desc,
        ics_uid=injected_uid,
    )
    ics = generate_ics_content(ev, reminder_minutes=15)
    lines = _unfold_ics(ics)

    assert lines[0] == "BEGIN:VCALENDAR"
    assert lines[-1] == "END:VCALENDAR"
    assert "DTSTART:20260308T063000Z" in lines
    assert "DTEND:20260308T073000Z" in lines
    assert any(l.startswith("DTSTAMP:") and l.endswith("Z") and len(l) == len("DTSTAMP:20260308T063000Z") for l in lines)
    assert "TRIGGER:-PT15M" in lines

    # No injected ATTENDEE / X-INJECT / extra VALARM properties may exist
    prop_names = [l.split(":", 1)[0].split(";", 1)[0] for l in lines]
    assert "ATTENDEE" not in prop_names
    assert "X-INJECT" not in prop_names
    assert prop_names.count("VALARM") == 0  # BEGIN:VALARM has prop_name BEGIN
    assert lines.count("BEGIN:VALARM") == 1
    assert lines.count("END:VALARM") == 1

    # Escaping check
    desc_line = next(l for l in lines if l.startswith("DESCRIPTION:") and "Line1" in l)
    assert "\\;" in desc_line
    assert "\\," in desc_line
    assert "\\\\" in desc_line
    assert "\\n" in desc_line

    # UTF-8 folding must round-trip exact Unicode title
    summary_line = next(l for l in lines if l.startswith("SUMMARY:"))
    assert summary_line == f"SUMMARY:{_escape_ics_text(long_unicode_title)}"
    assert "\x00" not in _fold_ics_line("SUMMARY:" + "अ" * 40)


@pytest.mark.integration
def test_sqlite_roundtrip_explicit_start_end_dependent_reminder_and_ics_api_download(
    test_db_url: str, client: TestClient
):
    # Explicit start/end & DST transition via LocalCalendarConnector + SQLite naive round-trip
    sf = get_session_factory()
    with sf() as db:
        with transactional_session(db):
            sess = ConversationSession(title="Explicit DST")
            db.add(sess)
            db.flush()
            intel = IntelligenceOutput(
                kind="new_plan",
                interpretation_mode="deterministic_fallback",
                language_detected="en",
                summary="New York DST Sync",
                actions=[
                    ProposedActionSpec(
                        ref_id="a1",
                        action_type="calendar_create_event",
                        params={
                            "title": "New York DST Sync",
                            "start_at_utc": "2026-03-08T01:30:00-05:00",
                            "end_at_utc": "2026-03-08T03:30:00-04:00",
                            "timezone": "America/New_York",
                            "description": "Crosses spring-forward DST cleanly",
                        },
                        human_title="New York DST Sync",
                        human_description="New York DST Sync",
                    )
                ],
            )
            plan = create_plan_from_intelligence(db, sess, "New York DST Sync", "America/New_York", intel)
            conn = LocalCalendarConnector()
            res = conn.execute(
                db,
                action_id=plan.actions[0].id,
                plan_id=plan.id,
                params={
                    "title": "New York DST Sync",
                    "start_at_utc": "2026-03-08T01:30:00-05:00",
                    "end_at_utc": "2026-03-08T03:30:00-04:00",
                    "timezone": "America/New_York",
                    "description": "Crosses spring-forward DST cleanly",
                },
                resolved_deps={},
            )
            assert res.final_status == ActionStatus.COMPLETED
            ev_id = res.payload["event_id"]

    # Confirm SQLite returns naive datetime and ICS export normalizes it accurately to UTC
    with sf() as db:
        loaded = db.get(CalendarEvent, ev_id)
        assert loaded is not None
        assert loaded.start_at_utc.tzinfo is None
        ics_direct = generate_ics_content(loaded)
        lines = _unfold_ics(ics_direct)
        assert "DTSTART:20260308T063000Z" in lines
        assert "DTEND:20260308T073000Z" in lines

    # End-to-end API workflow: plan with calendar + 45-min reminder -> approve -> execute -> download .ics
    interp = client.post(
        "/api/v1/commands/interpret",
        json={
            "text": "On 2026-11-28 at 12:00 PM add calendar event Lunch Briefing and remind me 45 minutes before",
            "timezone": "Asia/Kolkata",
        },
    )
    assert interp.status_code == 200
    plan = interp.json()["plan"]
    assert client.post(f"/api/v1/plans/{plan['id']}/approve", json={"plan_version": 1, "decision": "approved"}).status_code == 200
    exe = client.post(f"/api/v1/plans/{plan['id']}/execute", json={"plan_version": 1})
    assert exe.status_code == 200

    cal_act = next(a for a in exe.json()["actions"] if a["action_type"] == "calendar_create_event")
    event_id = cal_act["result_payload"]["event_id"]
    uid_expected = cal_act["result_payload"]["ics_uid"]

    dl1 = client.get(f"/api/v1/calendar/events/{event_id}/ics")
    dl2 = client.get(f"/api/v1/calendar/events/{event_id}/ics")
    assert dl1.status_code == 200
    assert dl1.headers["content-type"].startswith("text/calendar")
    assert f'filename="autocore-{event_id}.ics"' in dl1.headers["content-disposition"]

    lines1 = _unfold_ics(dl1.text)
    lines2 = _unfold_ics(dl2.text)
    # 12:00 PM IST == 06:30 UTC; default 60 min -> 07:30 UTC
    assert "DTSTART:20261128T063000Z" in lines1
    assert "DTEND:20261128T073000Z" in lines1
    assert "TRIGGER:-PT45M" in lines1
    uid_line_1 = next(l for l in lines1 if l.startswith("UID:"))
    uid_line_2 = next(l for l in lines2 if l.startswith("UID:"))
    assert uid_line_1 == uid_line_2 == f"UID:{uid_expected}"

    # LocalCalendarExportConnector also preserves linked VALARM
    with sf() as db:
        export_res = LocalCalendarExportConnector().execute(
            db, "act_exp_test", plan["id"], {"event_id": event_id}, {}
        )
        assert export_res.final_status == ActionStatus.AWAITING_USER_ACTION
        assert "TRIGGER:-PT45M" in export_res.payload["ics_content"]


@pytest.mark.integration
def test_approval_plan_id_check_and_failed_action_not_reset_on_approve(test_db_url: str):
    init_engine(test_db_url)
    run_alembic_migrations(test_db_url)
    sf = get_session_factory()

    with sf() as db:
        with transactional_session(db):
            sess = ConversationSession(title="Approval Safety")
            db.add(sess)
            db.flush()
            intel = IntelligenceOutput(
                kind="new_plan",
                interpretation_mode="deterministic_fallback",
                language_detected="en",
                summary="Two tasks",
                actions=[
                    ProposedActionSpec(
                        ref_id="a1",
                        action_type="task_create",
                        params={"title": "Failed Task", "timezone": "UTC"},
                        human_title="Task 1",
                        human_description="Task 1",
                    ),
                    ProposedActionSpec(
                        ref_id="a2",
                        action_type="task_create",
                        params={"title": "Pending Task", "timezone": "UTC"},
                        human_title="Task 2",
                        human_description="Task 2",
                    ),
                ],
            )
            plan = create_plan_from_intelligence(db, sess, "Create two tasks", "UTC", intel)
            a_failed, a_pending = plan.actions[0], plan.actions[1]

            # Mismatched ApprovalRecord.plan_id must NOT validate approval
            other_plan = Plan(
                session_id=sess.id,
                current_version=1,
                status="draft",
                source_transcript="other",
                timezone="UTC",
            )
            db.add(other_plan)
            db.flush()
            db.add(
                ApprovalRecord(
                    plan_id=other_plan.id,
                    action_id=a_failed.id,
                    plan_version=a_failed.plan_version,
                    params_hash=a_failed.params_hash,
                    decision="approved",
                    approved_via="ui",
                    is_valid=True,
                )
            )
            db.flush()
            assert has_valid_approval(db, a_failed) is False

            # Simulate a_failed having a valid approval on its own plan, then transitioning to FAILED
            db.add(
                ApprovalRecord(
                    plan_id=plan.id,
                    action_id=a_failed.id,
                    plan_version=a_failed.plan_version,
                    params_hash=a_failed.params_hash,
                    decision="approved",
                    approved_via="ui",
                    is_valid=True,
                )
            )
            a_failed.status = ActionStatus.FAILED.value
            db.flush()

            # Approving only the FAILED action must raise ValidationDomainError and leave status=failed
            with pytest.raises(ValidationDomainError):
                record_plan_approvals(db, plan, plan.current_version, [a_failed.id], "approved", "ui")
            assert a_failed.status == ActionStatus.FAILED.value

            # Approving the whole plan approves a_pending to READY while keeping a_failed FAILED
            record_plan_approvals(db, plan, plan.current_version, None, "approved", "ui")
            assert a_failed.status == ActionStatus.FAILED.value
            assert a_pending.status == ActionStatus.READY.value

            # Proper retry_failed_action recovers a_failed cleanly
            retry_failed_action(db, plan, a_failed.id, plan.current_version)
            assert a_failed.status == ActionStatus.COMPLETED.value
            assert a_pending.status == ActionStatus.READY.value

    dispose_engine()


@pytest.mark.integration
def test_execute_plan_two_phase_savepoint_rollback_and_crash_persistence(
    test_db_url: str, monkeypatch: pytest.MonkeyPatch
):
    init_engine(test_db_url)
    run_alembic_migrations(test_db_url)
    sf = get_session_factory()

    # 1. Partial connector DB write rolled back by savepoint when connector raises, preserving ExecutionAttempt
    with sf() as db:
        sess = ConversationSession(title="Savepoint Test")
        db.add(sess)
        db.flush()
        intel = IntelligenceOutput(
            kind="new_plan",
            interpretation_mode="deterministic_fallback",
            language_detected="en",
            summary="Create event",
            actions=[
                ProposedActionSpec(
                    ref_id="a1",
                    action_type="calendar_create_event",
                    params={
                        "title": "Crash Before Finish",
                        "start_at_utc": "2026-11-28T10:00:00+00:00",
                        "duration_minutes": 60,
                        "timezone": "UTC",
                    },
                    human_title="Calendar event",
                    human_description="Calendar event",
                )
            ],
        )
        plan = create_plan_from_intelligence(db, sess, "Add event", "UTC", intel)
        record_plan_approvals(db, plan, 1, None, "approved", "ui")
        db.commit()
        plan_id = plan.id
        action_id = plan.actions[0].id

    registry = get_connector_registry()
    cal_conn = registry.get_for_action_type(ActionType.CALENDAR_CREATE_EVENT)
    assert cal_conn is not None
    seen_executing_on_disk: list[tuple[str, bool, str]] = []

    def _partial_write_then_crash(db_sess, act_id, p_id, params, deps):
        # Verify Phase 1 ALREADY committed EXECUTING + ExecutionAttempt(status='executing') to SQLite!
        db_path = test_db_url.removeprefix("sqlite:///")
        with contextlib.closing(sqlite3.connect(db_path, timeout=5.0)) as ext:
            act_row = ext.execute(
                "SELECT status, execution_claimed FROM actions WHERE id = ?", (act_id,)
            ).fetchone()
            att_row = ext.execute(
                "SELECT status FROM execution_attempts WHERE action_id = ? AND attempt_number = 1",
                (act_id,),
            ).fetchone()
            seen_executing_on_disk.append((act_row[0], bool(act_row[1]), att_row[0]))

        # Write a partial CalendarEvent inside the savepoint, then fail
        db_sess.add(
            CalendarEvent(
                action_id=act_id,
                title="Uncommitted Partial Event",
                start_at_utc=datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc),
                end_at_utc=datetime(2026, 11, 28, 11, 0, tzinfo=timezone.utc),
                timezone="UTC",
                ics_uid="partial-rollback@autocore.local",
            )
        )
        db_sess.flush()
        raise RuntimeError("simulated mid-connector exception")

    monkeypatch.setattr(cal_conn, "execute", _partial_write_then_crash)

    # Call execute_plan directly WITHOUT an outer transactional_session wrapper
    with sf() as db:
        loaded_plan = db.get(Plan, plan_id)
        assert loaded_plan is not None
        execute_plan(db, loaded_plan, 1)

    assert seen_executing_on_disk == [("executing", True, "executing")]

    with sf() as db:
        # Partial CalendarEvent must have been rolled back by savepoint
        assert db.scalars(select(CalendarEvent)).all() == []
        act = db.get(ActionRecord, action_id)
        assert act is not None
        assert act.status == ActionStatus.FAILED.value
        assert act.execution_claimed is False
        att = db.scalars(select(ExecutionAttempt).where(ExecutionAttempt.action_id == action_id)).one()
        assert att.status == ActionStatus.FAILED.value
        assert att.error_message == "simulated mid-connector exception"

    dispose_engine()


@pytest.mark.integration
def test_execute_plan_real_subprocess_crash_commits_phase1_before_connector(tmp_path: Path):
    db_path = tmp_path / "phase1_crash.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    backend_dir = REPO_ROOT / "backend"
    child_code = f"""
import os, sys
sys.path.insert(0, {str(backend_dir)!r})
from app.connectors.registry import get_connector_registry
from app.main import run_alembic_migrations
from app.orchestration.engine import execute_plan, record_plan_approvals
from app.persistence.database import init_engine, get_session_factory, transactional_session
from app.persistence.models import ConversationSession, TaskItem
from app.planning.engine import create_plan_from_intelligence
from app.schemas.actions import ActionType
from app.schemas.intelligence import IntelligenceOutput, ProposedActionSpec

db_url = {db_url!r}
init_engine(db_url)
run_alembic_migrations(db_url)
sf = get_session_factory()
with sf() as db:
    with transactional_session(db):
        sess = ConversationSession(title="Real Crash")
        db.add(sess)
        db.flush()
        intel = IntelligenceOutput(
            kind="new_plan",
            interpretation_mode="deterministic_fallback",
            language_detected="en",
            summary="Task",
            actions=[ProposedActionSpec(
                ref_id="a1",
                action_type="task_create",
                params={{"title": "Should Rollback", "timezone": "UTC"}},
                human_title="Task",
                human_description="Task",
            )],
        )
        plan = create_plan_from_intelligence(db, sess, "Add task", "UTC", intel)
        record_plan_approvals(db, plan, 1, None, "approved", "ui")
        plan_id = plan.id

conn = get_connector_registry().get_for_action_type(ActionType.TASK_CREATE)
def _crash_mid_connector(db_sess, act_id, p_id, params, deps):
    db_sess.add(TaskItem(action_id=act_id, plan_id=p_id, title="Uncommitted", timezone="UTC", status="pending"))
    db_sess.flush()
    print("PLAN_ID=" + p_id, flush=True)
    os._exit(99)
conn.execute = _crash_mid_connector

with sf() as db:
    from app.persistence.models import Plan
    p = db.get(Plan, plan_id)
    execute_plan(db, p, 1)
"""
    proc = subprocess.run([sys.executable, "-c", child_code], capture_output=True, text=True, check=False)
    assert proc.returncode == 99, f"exit={proc.returncode} stderr={proc.stderr}"
    plan_id = next(line.split("=", 1)[1].strip() for line in proc.stdout.splitlines() if line.startswith("PLAN_ID="))

    # Restart AutoCore: Phase 1 EXECUTING must be reconciled to unknown_outcome, and uncommitted TaskItem absent
    app = create_app(Settings(database_url=db_url, llm_provider="disabled", stt_enabled=False))
    with TestClient(app) as client:
        plan_body = client.get(f"/api/v1/plans/{plan_id}").json()
        assert plan_body["actions"][0]["status"] == "unknown_outcome"
        assert plan_body["actions"][0]["error_code"] == "INTERRUPTED_UNKNOWN_OUTCOME"
        assert client.get("/api/v1/tasks").json() == []
    dispose_engine()


@pytest.mark.integration
def test_sqlite_pragmas_lifecycle_and_backup_verify_restore_with_active_wal(tmp_path: Path):
    db_path = tmp_path / "primary_wal.db"
    db_url = f"sqlite:///{db_path.as_posix()}"

    # Verify init_engine disposes previous engine and configures busy_timeout=5000 + WAL
    e1 = init_engine(db_url)
    e2 = init_engine(db_url)
    assert e1 is not e2
    run_alembic_migrations(db_url)

    with e2.connect() as conn:
        assert conn.execute(text("PRAGMA busy_timeout;")).scalar() == 5000
        assert str(conn.execute(text("PRAGMA journal_mode;")).scalar()).lower() == "wal"
        assert conn.execute(text("PRAGMA foreign_keys;")).scalar() == 1

    # Verify nested transactional_session uses savepoint without prematurely committing outer tx
    sf = get_session_factory()
    with sf() as db:
        with transactional_session(db):
            s1 = ConversationSession(title="Outer")
            db.add(s1)
            db.flush()
            with pytest.raises(RuntimeError):
                with transactional_session(db):
                    s2 = ConversationSession(title="InnerRollback")
                    db.add(s2)
                    db.flush()
                    raise RuntimeError("inner fail")
            # Outer session survives inner savepoint rollback
            assert db.get(ConversationSession, s1.id) is not None

    with sf() as db:
        titles = [s.title for s in db.scalars(select(ConversationSession)).all()]
        assert titles == ["Outer"]

    # Create active uncheckpointed WAL writes via FastAPI TestClient
    app = create_app(Settings(database_url=db_url, llm_provider="disabled", stt_enabled=False))
    with TestClient(app) as client:
        assert client.post("/api/v1/contacts", json={"name": "WAL Contact", "phone": "+919800008888"}).status_code == 201
        p = client.post(
            "/api/v1/commands/interpret",
            json={"text": "Tomorrow 10 AM dentist appointment and create task bring reports"},
        ).json()["plan"]
        client.post(f"/api/v1/plans/{p['id']}/approve", json={"plan_version": 1, "decision": "approved"})
        ex = client.post(f"/api/v1/plans/{p['id']}/execute", json={"plan_version": 1})
        assert ex.status_code == 200
        assert ex.json()["status"] == "completed"

        # Hold a separate live SQLite connection writing uncheckpointed WAL data while backup runs
        live_conn = sqlite3.connect(str(db_path), timeout=5.0)
        try:
            live_conn.execute("PRAGMA journal_mode=WAL;")
            live_conn.execute("PRAGMA wal_autocheckpoint=0;")
            live_conn.execute(
                "INSERT INTO contacts (id, name, normalized_name, is_demo, aliases_json, created_at, updated_at) "
                "VALUES ('cnt_wal_live', 'Uncheckpointed WAL', 'uncheckpointed wal', 0, '[]', datetime('now'), datetime('now'))"
            )
            live_conn.commit()
            wal_file = Path(f"{db_path}-wal")
            assert wal_file.exists() and wal_file.stat().st_size > 0

            backup_path = tmp_path / "snapshots" / "autocore_snap.db"
            b_proc = subprocess.run(
                [sys.executable, str(BACKUP_SCRIPT), "--backup", str(backup_path), "--source", str(db_path)],
                capture_output=True,
                text=True,
                check=False,
            )
            assert b_proc.returncode == 0, f"backup failed: {b_proc.stderr}"
            b_report = json.loads(b_proc.stdout)
            assert b_report["status"] == "ok"
            assert b_report["table_counts"]["contacts"] == 2
            assert b_report["table_counts"]["calendar_events"] == 1
            assert b_report["table_counts"]["tasks"] == 1
        finally:
            live_conn.close()

    dispose_engine()

    # --verify must pass on valid backup and fail on corrupted backup
    v_ok = subprocess.run(
        [sys.executable, str(BACKUP_SCRIPT), "--verify", str(backup_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert v_ok.returncode == 0, v_ok.stderr

    corrupt_path = tmp_path / "corrupt.db"
    corrupt_path.write_bytes(b"not-a-valid-sqlite-database")
    v_bad = subprocess.run(
        [sys.executable, str(BACKUP_SCRIPT), "--verify", str(corrupt_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert v_bad.returncode != 0

    # --restore must refuse overwriting a target with non-empty WAL unless --force is passed
    stopped_wal_target = tmp_path / "stopped_target.db"
    stopped_wal_target.write_bytes(backup_path.read_bytes())
    Path(f"{stopped_wal_target}-wal").write_bytes(b"\x00" * 64)
    r_refused = subprocess.run(
        [sys.executable, str(BACKUP_SCRIPT), "--restore", str(backup_path), "--target", str(stopped_wal_target)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_refused.returncode != 0

    # Clean restore into fresh target and verify full app readback
    restored_path = tmp_path / "restored" / "autocore_restored.db"
    r_ok = subprocess.run(
        [sys.executable, str(BACKUP_SCRIPT), "--restore", str(backup_path), "--target", str(restored_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_ok.returncode == 0, r_ok.stderr

    restored_url = f"sqlite:///{restored_path.as_posix()}"
    restored_app = create_app(Settings(database_url=restored_url, llm_provider="disabled", stt_enabled=False))
    with TestClient(restored_app) as r_client:
        assert len(r_client.get("/api/v1/contacts").json()) == 2
        assert len(r_client.get("/api/v1/calendar/events").json()) == 1
        assert len(r_client.get("/api/v1/tasks").json()) == 1
    dispose_engine()

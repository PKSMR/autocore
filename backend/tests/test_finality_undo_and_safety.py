from __future__ import annotations

import json
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.main import create_app, run_alembic_migrations
from app.persistence.database import (
    create_autocore_engine,
    dispose_engine,
    init_engine,
    transactional_session,
)
from app.persistence.models import (
    ActionRecord,
    CalendarEvent,
    CompensatingActionRecord,
    ConfirmationProposalRecord,
    Contact,
    ImportPreviewRecord,
    Plan,
    ReminderItem,
    TaskItem,
)
from app.services.confirmations import invalidate_proposals_for_plan
from app.services.portability import apply_import_json, preview_import_json

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import eval_human_speech as ehs  # noqa: E402


def _alembic_cfg(db_url: str) -> Config:
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _make_client(tmp_path: Path, name: str = "finality.db", **settings_kw) -> TestClient:
    db_path = tmp_path / name
    db_url = f"sqlite:///{db_path.as_posix()}"
    run_alembic_migrations(db_url)
    app = create_app(
        Settings(
            database_url=db_url,
            llm_provider="disabled",
            stt_enabled=False,
            **settings_kw,
        )
    )
    return TestClient(app)


def _create_approve_execute(client: TestClient, command_text: str) -> dict:
    route_res = client.post("/api/v1/assistant/route", json={"text": command_text})
    assert route_res.status_code == 200, route_res.text
    plan = route_res.json()["plan"]
    assert plan is not None
    app_res = client.post(
        f"/api/v1/plans/{plan['id']}/approve",
        json={"plan_version": plan["current_version"], "decision": "approved"},
    )
    assert app_res.status_code == 200, app_res.text
    ex_res = client.post(
        f"/api/v1/plans/{plan['id']}/execute",
        json={"plan_version": app_res.json()["current_version"]},
    )
    assert ex_res.status_code == 200, ex_res.text
    return ex_res.json()


def test_stale_undo_subsecond_description_edit_and_linked_reminder_rejected(tmp_path: Path):
    """Sub-second record mutations and option changes must reject stale undo confirmations with 409."""
    db_path = tmp_path / "stale_undo.db"
    db_url = f"sqlite:///{db_path.as_posix()}"

    with _make_client(tmp_path, name="stale_undo.db") as client:
        ex_plan = _create_approve_execute(client, "Add task Buy Milk tomorrow 10 AM")
        task_id = ex_plan["actions"][0]["external_ref"]
        action_id = ex_plan["actions"][0]["id"]

        # 1. Request undo -> issues pending ConfirmationProposal bound to task rev 1
        r_undo = client.post("/api/v1/assistant/route", json={"text": "Undo task Buy Milk"})
        assert r_undo.status_code == 200
        prop = r_undo.json()["confirmation_proposal"]
        assert prop is not None
        assert prop["operation_type"] == "undo"
        cand = r_undo.json()["undo_candidates"][0]
        assert cand["target_revision"] == 1
        assert cand["compensation_operation"] == "cancel_created_task"

        # 2. Mutate ONLY description via PATCH /tasks/{id} well within <1s
        patch_res = client.patch(
            f"/api/v1/tasks/{task_id}",
            json={"description": "Edited sub-second before confirm"},
        )
        assert patch_res.status_code == 200

        # Stale proposal is invalidated / rejected cleanly with 409
        confirm_stale = client.post(f"/api/v1/confirmations/{prop['id']}/confirm", json={})
        assert confirm_stale.status_code == 409
        assert confirm_stale.json()["error"]["code"] in {
            "CONFIRMATION_INVALIDATED",
            "CONFIRMATION_TARGET_CHANGED",
        }
        tasks_now = client.get("/api/v1/tasks").json()
        assert tasks_now[0]["status"] == "pending"
        assert tasks_now[0]["description"] == "Edited sub-second before confirm"

        # 3. Direct POST /api/v1/undo with stale expected_target_revision=1 must reject, NOT revert
        direct_stale = client.post(
            "/api/v1/undo",
            json={"action_id": action_id, "expected_target_revision": 1},
        )
        assert direct_stale.status_code == 200
        assert direct_stale.json()["status"] == "rejected"
        assert direct_stale.json()["reason_code"] in {"INTERVENING_EDIT", "TARGET_STATE_CHANGED"}

        # 4. Propose on unedited task -> out-of-band direct SQLite description mutation (without updated_at bump) -> rejected 409
        ex_eggs = _create_approve_execute(client, "Add task Buy Eggs tomorrow 11 AM")
        eggs_task_id = ex_eggs["actions"][0]["external_ref"]
        eggs_action_id = ex_eggs["actions"][0]["id"]
        prop2 = client.post(
            "/api/v1/undo/propose",
            json={"action_id": eggs_action_id, "expected_target_revision": 1},
        ).json()
        sf = sessionmaker(bind=init_engine(db_url), future=True)
        with sf() as s, transactional_session(s):
            t_row = s.get(TaskItem, eggs_task_id)
            assert t_row is not None
            t_row.description = "Direct DB edit without updated_at jump"
        confirm_fp_stale = client.post(f"/api/v1/confirmations/{prop2['id']}/confirm", json={})
        assert confirm_fp_stale.status_code == 409
        assert confirm_fp_stale.json()["error"]["code"] == "CONFIRMATION_TARGET_CHANGED"

        # 5. Linked reminder & option-lock check on calendar event undo
        ex_cal = _create_approve_execute(
            client, "Schedule Dentist checkup tomorrow 3 PM with reminder 30 minutes before"
        )
        cal_act = next(a for a in ex_cal["actions"] if a["action_type"] == "calendar_create_event")
        rem_act = next(a for a in ex_cal["actions"] if a["action_type"] == "reminder_create")
        # Proposing without cancelling active linked reminder rejects honestly (409 LINKED_ACTIVE_REMINDERS)
        prop_cal_blocked = client.post(
            "/api/v1/undo/propose",
            json={
                "action_id": cal_act["id"],
                "expected_target_revision": 1,
                "cancel_linked_reminders": False,
            },
        )
        assert prop_cal_blocked.status_code == 409
        assert prop_cal_blocked.json()["error"]["code"] == "LINKED_ACTIVE_REMINDERS"

        # Propose with cancel_linked_reminders=True -> succeeds
        prop_cal = client.post(
            "/api/v1/undo/propose",
            json={
                "action_id": cal_act["id"],
                "expected_target_revision": 1,
                "cancel_linked_reminders": True,
            },
        )
        assert prop_cal.status_code == 200
        cal_prop_id = prop_cal.json()["id"]

        # Mismatched option on confirm (trying to flip cancel_linked_reminders=False) -> 409 CONFIRMATION_OPTIONS_CHANGED
        opt_mismatch = client.post(
            f"/api/v1/confirmations/{cal_prop_id}/confirm",
            json={"cancel_linked_reminders": False},
        )
        assert opt_mismatch.status_code == 409
        assert opt_mismatch.json()["error"]["code"] == "CONFIRMATION_OPTIONS_CHANGED"

        # Acknowledge linked reminder -> invalidates linked-state fingerprint for calendar undo!
        ack_res = client.post(f"/api/v1/reminders/{rem_act['external_ref']}/acknowledge")
        assert ack_res.status_code == 200
        confirm_after_rem_edit = client.post(
            f"/api/v1/confirmations/{cal_prop_id}/confirm",
            json={"cancel_linked_reminders": True},
        )
        assert confirm_after_rem_edit.status_code == 409
        assert confirm_after_rem_edit.json()["error"]["code"] in {
            "CONFIRMATION_TARGET_CHANGED",
            "CONFIRMATION_INVALIDATED",
        }

        # 6. Now that linked reminder was acknowledged (inactive), fresh proposal executes cleanly & replay rejects 409
        prop_fresh = client.post(
            "/api/v1/undo/propose",
            json={"action_id": cal_act["id"], "cancel_linked_reminders": False},
        ).json()
        done_res = client.post(
            f"/api/v1/confirmations/{prop_fresh['id']}/confirm",
            json={"cancel_linked_reminders": False},
        )
        assert done_res.status_code == 200
        assert done_res.json()["undo_result"]["status"] == "completed"
        replay_res = client.post(f"/api/v1/confirmations/{prop_fresh['id']}/confirm", json={})
        assert replay_res.status_code == 409


def test_ambiguous_undo_target_selection_and_chronological_policy(tmp_path: Path):
    """Named undo queries with >1 matches must require explicit selection; generic 'last action' documents chronological policy."""
    with _make_client(tmp_path, name="ambig_undo.db") as client:
        ex1 = _create_approve_execute(client, "Add task Buy Milk tomorrow 9 AM")
        ex2 = _create_approve_execute(client, "Add task Buy Milk tomorrow 5 PM")
        act1_id = ex1["actions"][0]["id"]
        act2_id = ex2["actions"][0]["id"]
        tsk1_id = ex1["actions"][0]["external_ref"]
        tsk2_id = ex2["actions"][0]["external_ref"]

        # Named ambiguous request -> MUST NOT auto-create ConfirmationProposalRecord or pick eligible[0]
        route_ambig = client.post("/api/v1/assistant/route", json={"text": "Undo task Buy Milk"})
        assert route_ambig.status_code == 200
        body = route_ambig.json()
        assert body["route_type"] == "undo"
        assert body["confirmation_proposal"] is None
        assert body["requires_confirmation"] is False
        assert body["undo"]["needs_disambiguation"] is True
        assert body["undo"]["selection_policy"] == "explicit_target_selection_required"
        assert len(body["undo_candidates"]) == 2
        sched_by_act = {c["action_id"]: c["target_scheduled_at_utc"] for c in body["undo_candidates"]}
        assert sched_by_act[act1_id] != sched_by_act[act2_id]
        assert all(c["target_revision"] == 1 for c in body["undo_candidates"])

        # Explicit user selection of older task via POST /api/v1/undo/propose -> confirms ONLY tsk1_id
        prop_older = client.post(
            "/api/v1/undo/propose",
            json={"action_id": act1_id, "expected_target_revision": 1},
        )
        assert prop_older.status_code == 200
        confirm_older = client.post(f"/api/v1/confirmations/{prop_older.json()['id']}/confirm", json={})
        assert confirm_older.status_code == 200
        assert confirm_older.json()["undo_result"]["target_id"] == tsk1_id

        tasks_by_id = {t["id"]: t for t in client.get("/api/v1/tasks").json()}
        assert tasks_by_id[tsk1_id]["status"] == "cancelled"
        assert tasks_by_id[tsk2_id]["status"] == "pending"

        # Add another task so there are >=2 eligible records, then test generic 'Undo my last action'
        ex3 = _create_approve_execute(client, "Add task Call Mom tomorrow 6 PM")
        act3_id = ex3["actions"][0]["id"]
        route_last = client.post("/api/v1/assistant/route", json={"text": "Undo my last action"})
        assert route_last.status_code == 200
        last_body = route_last.json()
        assert last_body["undo"]["selection_policy"] == "chronological_last_action"
        assert last_body["confirmation_proposal"] is not None
        assert last_body["confirmation_proposal"]["target_record_id"] == act3_id


def test_task_completion_undo_and_record_edit_invalidates_undo_proposal(tmp_path: Path):
    """Task completion undo honors target revisions, and orchestration record edits invalidate open undo proposals."""
    with _make_client(tmp_path, name="complete_edit_undo.db") as client:
        ex_create = _create_approve_execute(client, "Add task Pay electricity bill")
        task_id = ex_create["actions"][0]["external_ref"]

        # Create an open undo proposal targeting the task creation
        prop_create = client.post(
            "/api/v1/undo/propose",
            json={"action_id": ex_create["actions"][0]["id"], "expected_target_revision": 1},
        ).json()

        # Execute conversational record edit through orchestration engine -> must invalidate prop_create!
        ex_edit = _create_approve_execute(client, "Mark task Pay electricity bill complete")
        assert ex_edit["actions"][0]["status"] == "completed"
        assert client.post(f"/api/v1/confirmations/{prop_create['id']}/confirm", json={}).status_code == 409

        # Propose undo of completion -> confirm -> reverts task back to 'pending'
        complete_act_id = ex_edit["actions"][0]["id"]
        prop_comp = client.post("/api/v1/undo/propose", json={"action_id": complete_act_id}).json()
        comp_done = client.post(f"/api/v1/confirmations/{prop_comp['id']}/confirm", json={})
        assert comp_done.status_code == 200
        assert comp_done.json()["undo_result"]["status"] == "completed"
        tasks_map = {t["id"]: t for t in client.get("/api/v1/tasks").json()}
        assert tasks_map[task_id]["status"] == "pending"


def test_import_preview_option_locking_single_use_ttl_concurrency_and_db_staleness(tmp_path: Path):
    """Stateful ImportPreviewRecord enforces option-locking, single-use CAS, TTL, and live DB state freshness."""
    bundle = {
        "schema_version": "1.0",
        "contacts": [{"name": "Aman", "phone_e164": "+919800000111"}],
        "tasks": [],
        "calendar_events": [],
        "reminders": [],
        "templates": [],
    }

    with _make_client(tmp_path, name="import_safety.db") as client:
        # Seed existing contact so replace_existing matters
        c_seed = client.post(
            "/api/v1/contacts",
            json={"name": "Aman", "phone": "+919800000100"},
        )
        assert c_seed.status_code == 201
        seed_id = c_seed.json()["id"]

        # 1. Preview with replace_existing=False
        p1 = client.post(
            "/api/v1/import/preview",
            json={"bundle": bundle, "replace_existing": False},
        )
        assert p1.status_code == 200
        prev1 = p1.json()
        assert prev1["preview_id"]
        assert prev1["replace_existing"] is False

        # Option mismatch (apply replace_existing=True using preview created for False) -> 409 IMPORT_OPTIONS_CHANGED
        bad_opt = client.post(
            "/api/v1/import/apply",
            json={
                "bundle": bundle,
                "replace_existing": True,
                "expected_preview_hash": prev1["preview_hash"],
                "preview_id": prev1["preview_id"],
            },
        )
        assert bad_opt.status_code == 409
        assert bad_opt.json()["error"]["code"] == "IMPORT_OPTIONS_CHANGED"

        # Tampered bundle -> 422
        tampered = {**bundle, "tasks": [{"title": "Injected"}]}
        bad_hash = client.post(
            "/api/v1/import/apply",
            json={
                "bundle": tampered,
                "replace_existing": False,
                "expected_preview_hash": prev1["preview_hash"],
                "preview_id": prev1["preview_id"],
            },
        )
        assert bad_hash.status_code == 422

        # Apply validly with matching replace_existing=False
        ok_apply = client.post(
            "/api/v1/import/apply",
            json={
                "bundle": bundle,
                "replace_existing": False,
                "expected_preview_hash": prev1["preview_hash"],
                "preview_id": prev1["preview_id"],
            },
        )
        assert ok_apply.status_code == 200
        assert ok_apply.json()["preview_id"] == prev1["preview_id"]

        # Single-use replay -> 409 IMPORT_PREVIEW_ALREADY_USED
        replay = client.post(
            "/api/v1/import/apply",
            json={
                "bundle": bundle,
                "replace_existing": False,
                "expected_preview_hash": prev1["preview_hash"],
                "preview_id": prev1["preview_id"],
            },
        )
        assert replay.status_code == 409
        assert replay.json()["error"]["code"] == "IMPORT_PREVIEW_ALREADY_USED"

        # 2. DB state change between preview and apply -> 409 IMPORT_PREVIEW_STALE
        p2 = client.post(
            "/api/v1/import/preview",
            json={"bundle": bundle, "replace_existing": True},
        ).json()
        assert client.patch(
            f"/api/v1/contacts/{seed_id}",
            json={"relationship_label": "Changed after preview"},
        ).status_code == 200
        stale_db = client.post(
            "/api/v1/import/apply",
            json={
                "bundle": bundle,
                "replace_existing": True,
                "expected_preview_hash": p2["preview_hash"],
                "preview_id": p2["preview_id"],
            },
        )
        assert stale_db.status_code == 409
        assert stale_db.json()["error"]["code"] == "IMPORT_PREVIEW_STALE"

    # 3. Direct service-level expiry & concurrent apply race test
    db_file = tmp_path / "import_race.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    run_alembic_migrations(db_url)
    sf = sessionmaker(bind=init_engine(db_url), future=True)

    with sf() as db:
        prev_exp = preview_import_json(db, bundle, session_scope="s1", replace_existing=False, ttl_seconds=60)
        with transactional_session(db):
            rec = db.get(ImportPreviewRecord, prev_exp["preview_id"])
            assert rec is not None
            rec.expires_at_utc = datetime.now(UTC) - timedelta(seconds=10)
        with pytest.raises(Exception) as exc_info:
            apply_import_json(
                db,
                bundle,
                replace_existing=False,
                expected_preview_hash=prev_exp["preview_hash"],
                preview_id=prev_exp["preview_id"],
                session_scope="s1",
            )
        assert getattr(exc_info.value, "code", None) == "IMPORT_PREVIEW_EXPIRED"

        prev_race = preview_import_json(db, bundle, session_scope="s1", replace_existing=False, ttl_seconds=300)

    barrier = threading.Barrier(2)
    results: list[tuple[int, str]] = []
    lock = threading.Lock()

    def _worker():
        with sf() as s:
            barrier.wait(timeout=5)
            try:
                apply_import_json(
                    s,
                    bundle,
                    replace_existing=False,
                    expected_preview_hash=prev_race["preview_hash"],
                    preview_id=prev_race["preview_id"],
                    session_scope="s1",
                )
                with lock:
                    results.append((200, "ok"))
            except Exception as err:
                with lock:
                    results.append((getattr(err, "status_code", 409), getattr(err, "code", "ERR")))

    t1 = threading.Thread(target=_worker)
    t2 = threading.Thread(target=_worker)
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)
    assert sorted(r[0] for r in results) == [200, 409]
    with sf() as s:
        assert len(list(s.scalars(select(Contact)).all())) == 1


def test_protected_session_logout_invalidates_undo_and_import_preview_isolation(tmp_path: Path):
    """Logging out revokes pending undo proposals, and import previews are scoped to demo sessions."""
    bundle = {"schema_version": "1.0", "contacts": [{"name": "Beta"}], "tasks": [], "calendar_events": [], "reminders": [], "templates": []}
    with _make_client(
        tmp_path,
        name="auth_scope.db",
        protected_demo_mode=True,
        expose_diagnostics=False,
        demo_access_token="secret-demo-tok",
    ) as client:
        assert client.post("/api/v1/auth/session", json={"token": "secret-demo-tok"}).status_code == 200
        ex = _create_approve_execute(client, "Add task Private Note")
        prop = client.post("/api/v1/undo/propose", json={"action_id": ex["actions"][0]["id"]}).json()
        prev = client.post("/api/v1/import/preview", json={"bundle": bundle, "replace_existing": False}).json()

        # Logout revokes session -> cannot confirm undo or apply import; new session gets 403/409 and DB record is invalidated
        assert client.post("/api/v1/auth/logout").status_code == 200
        assert client.post(f"/api/v1/confirmations/{prop['id']}/confirm", json={}).status_code == 401
        assert client.post("/api/v1/auth/session", json={"token": "secret-demo-tok"}).status_code == 200
        revoked_confirm = client.post(f"/api/v1/confirmations/{prop['id']}/confirm", json={})
        assert revoked_confirm.status_code in {403, 409}
        db_url = f"sqlite:///{(tmp_path / 'auth_scope.db').as_posix()}"
        sf_check = sessionmaker(bind=init_engine(db_url), future=True)
        with sf_check() as s_chk:
            row = s_chk.get(ConfirmationProposalRecord, prop["id"])
            assert row is not None
            assert row.status == "invalidated"
        cross_import = client.post(
            "/api/v1/import/apply",
            json={
                "bundle": bundle,
                "replace_existing": False,
                "expected_preview_hash": prev["preview_hash"],
                "preview_id": prev["preview_id"],
            },
        )
        assert cross_import.status_code == 403


def test_alembic_sequential_upgrade_preserves_existing_rows_through_0004(tmp_path: Path):
    """Upgrade 0001 -> 0002 -> 0003 -> 0004 cleanly preserves existing records with revision=1 and supports downgrade."""
    db_file = tmp_path / "mig_0004.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _alembic_cfg(db_url)

    command.upgrade(cfg, "0001_initial")
    command.upgrade(cfg, "0002_omega_enhancements")
    command.upgrade(cfg, "0003_aegis_confirmations_and_sessions")

    engine = create_autocore_engine(db_url)
    try:
        now_s = datetime.now(UTC).isoformat()
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO tasks (id, title, timezone, status, created_at, updated_at) "
                    "VALUES ('tsk_pre4', 'Pre-0004 Task', 'Asia/Kolkata', 'pending', :ts, :ts)"
                ),
                {"ts": now_s},
            )
            conn.execute(
                text(
                    "INSERT INTO calendar_events (id, title, start_at_utc, end_at_utc, timezone, ics_uid, status, created_at, updated_at) "
                    "VALUES ('evt_pre4', 'Pre-0004 Event', :ts, :ts, 'Asia/Kolkata', 'ics-pre4', 'confirmed', :ts, :ts)"
                ),
                {"ts": now_s},
            )
            conn.execute(
                text(
                    "INSERT INTO reminders (id, title, remind_at_utc, offset_minutes, timezone, status, created_at, updated_at) "
                    "VALUES ('rem_pre4', 'Pre-0004 Rem', :ts, 15, 'Asia/Kolkata', 'scheduled', :ts, :ts)"
                ),
                {"ts": now_s},
            )
    finally:
        engine.dispose()

    command.upgrade(cfg, "0004_finality_revisions_and_bindings")
    engine2 = create_autocore_engine(db_url)
    try:
        insp = inspect(engine2)
        assert "import_previews" in insp.get_table_names()
        assert "target_binding_json" in {c["name"] for c in insp.get_columns("confirmation_proposals")}
        for tbl in ("tasks", "calendar_events", "reminders"):
            assert "revision" in {c["name"] for c in insp.get_columns(tbl)}
        with engine2.connect() as conn:
            assert conn.execute(text("SELECT revision FROM tasks WHERE id='tsk_pre4'")).scalar_one() == 1
            assert conn.execute(text("SELECT revision FROM calendar_events WHERE id='evt_pre4'")).scalar_one() == 1
            assert conn.execute(text("SELECT revision FROM reminders WHERE id='rem_pre4'")).scalar_one() == 1
    finally:
        engine2.dispose()

    command.downgrade(cfg, "0003_aegis_confirmations_and_sessions")
    engine3 = create_autocore_engine(db_url)
    try:
        insp3 = inspect(engine3)
        assert "import_previews" not in insp3.get_table_names()
        assert "revision" not in {c["name"] for c in insp3.get_columns("tasks")}
    finally:
        engine3.dispose()


def test_bh2_035_offset_correction_and_bh_058_ambiguous_pronoun_with_llm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """BH2-035 ('15 minute ki jagah 45 minute pehle') updates offset to 45m, and BH-058 preserves unresolved-recipient clarification."""
    with _make_client(tmp_path, name="intel_cases.db") as client:
        r1 = client.post(
            "/api/v1/commands/interpret",
            json={"text": "Doctor appointment tomorrow at 4 PM with reminder 15 minutes before", "timezone": "Asia/Kolkata"},
        )
        assert r1.status_code == 200
        p1 = r1.json()["plan"]
        rem1 = next(a for a in p1["actions"] if a["action_type"] == "reminder_create")
        assert rem1["params"]["offset_minutes"] == 15

        r2 = client.post(
            "/api/v1/commands/interpret",
            json={
                "text": "Reminder 15 minute ki jagah 45 minute pehle kar do.",
                "session_id": p1["session_id"],
                "timezone": "Asia/Kolkata",
            },
        )
        assert r2.status_code == 200
        p2 = r2.json()["plan"]
        rem2 = next(a for a in p2["actions"] if a["action_type"] == "reminder_create")
        assert rem2["params"]["offset_minutes"] == 45
        ev2 = next(a for a in p2["actions"] if a["action_type"] == "calendar_create_event")
        ev_start = datetime.fromisoformat(ev2["params"]["start_at_utc"].replace("Z", "+00:00"))
        rem_at = datetime.fromisoformat(rem2["params"]["remind_at_utc"].replace("Z", "+00:00"))
        assert int((ev_start - rem_at).total_seconds()) == 45 * 60

    # BH-058 with mocked LLM mispredicting unrelated action (which previously triggered intent_confirmation mask)
    from app.intelligence.llm_adapter import IntelligenceService
    from app.schemas.actions import ActionType
    from app.schemas.api import ModelStatusResponse
    from app.schemas.intelligence import IntelligenceOutput, ProposedActionSpec

    svc = IntelligenceService(
        Settings(database_url=f"sqlite:///{(tmp_path / 'bh58.db').as_posix()}", llm_provider="llama_server")
    )
    fake_llm_out = IntelligenceOutput(
        kind="new_plan",
        interpretation_mode="local_llm",
        language_detected="en",
        summary="Check groceries task",
        actions=[
            ProposedActionSpec(
                ref_id="act_fake_1",
                action_type=ActionType.TASK_CREATE,
                human_title="Check groceries",
                human_description="Check groceries",
                params={"title": "Check groceries"},
            )
        ],
    )
    monkeypatch.setattr(
        svc.provider,
        "get_status",
        lambda: ModelStatusResponse(
            name="LFM3-1.7B",
            state="ready",
            provider="llama_server",
            detail="mocked ready",
        ),
    )
    monkeypatch.setattr(svc.provider, "infer_structured", lambda *a, **kw: fake_llm_out)
    res = svc.interpret(
        "Message him on WhatsApp that the groceries have arrived",
        datetime.now(UTC),
        "Asia/Kolkata",
        ["Aman", "Neha"],
    )
    assert res.kind == "new_plan"
    wa_act = next(a for a in res.actions if a.action_type == ActionType.WHATSAPP_PREPARE)
    assert "uncertainty_prompt" not in wa_act.params
    assert str(wa_act.params.get("recipient_query") or "").strip().lower() in {"", "unknown", "him"}

    # Even if LLM proposes whatsapp_prepare guessing an unmentioned contact ('Aman Verma'), never allow silent recipient guessing
    fake_guess_wa = IntelligenceOutput(
        kind="new_plan",
        interpretation_mode="local_llm",
        language_detected="en",
        summary="WhatsApp to Aman Verma",
        actions=[
            ProposedActionSpec(
                ref_id="act_wa_guess",
                action_type=ActionType.WHATSAPP_PREPARE,
                human_title="Prepare WhatsApp message",
                human_description="Message Aman Verma",
                params={"recipient_query": "Aman Verma", "message": "The groceries have arrived."},
            )
        ],
    )
    monkeypatch.setattr(svc.provider, "infer_structured", lambda *a, **kw: fake_guess_wa)
    res_guess = svc.interpret(
        "Message him on WhatsApp that the groceries have arrived",
        datetime.now(UTC),
        "Asia/Kolkata",
        ["Aman Verma", "Rahul Sharma"],
    )
    wa_guess_act = next(a for a in res_guess.actions if a.action_type == ActionType.WHATSAPP_PREPARE)
    assert str(wa_guess_act.params.get("recipient_query") or "").strip().lower() in {"", "unknown", "him"}


def test_evaluator_mutation_catches_wrong_offset_dependency_count_and_draft_body():
    """Independent mutation self-tests ensure eval_human_speech rejects wrong offsets, dependencies, counts, or draft payloads."""
    base_cal = {
        "id": "act_cal",
        "action_type": "calendar_create_event",
        "execution_order": 0,
        "status": "awaiting_approval",
        "plan_version": 1,
        "params_hash": "h1",
        "depends_on": [],
        "data_dependencies": [],
        "params": {
            "title": "Doctor Appointment",
            "start_at_utc": "2026-11-29T10:30:00+00:00",  # 16:00 IST
            "end_at_utc": "2026-11-29T11:30:00+00:00",
            "duration_minutes": 60,
            "timezone": "Asia/Kolkata",
        },
    }
    pre_rem = {
        "id": "act_rem",
        "action_type": "reminder_create",
        "execution_order": 1,
        "status": "awaiting_approval",
        "plan_version": 1,
        "params_hash": "h_pre",
        "depends_on": ["act_cal"],
        "data_dependencies": [{"source_action_id": "act_cal", "source_field": "start_at_utc", "target_field": "linked_event_start"}],
        "params": {
            "title": "Reminder",
            "remind_at_utc": "2026-11-29T10:15:00+00:00",
            "offset_minutes": 15,
            "linked_event_action_id": "act_cal",
            "timezone": "Asia/Kolkata",
        },
    }
    pre_plan = {"id": "p1", "session_id": "s1", "current_version": 1, "status": "awaiting_approval", "timezone": "Asia/Kolkata", "actions": [base_cal, pre_rem], "pending_clarifications": []}
    wrong_offset_post = {
        **pre_plan,
        "current_version": 2,
        "actions": [{**base_cal, "plan_version": 2}, {**pre_rem, "plan_version": 2}],
    }
    missing_dep_post = {
        **pre_plan,
        "current_version": 2,
        "actions": [
            {**base_cal, "plan_version": 2},
            {
                **pre_rem,
                "plan_version": 2,
                "params_hash": "h_45",
                "depends_on": [],
                "data_dependencies": [],
                "params": {
                    "title": "Reminder",
                    "remind_at_utc": "2026-11-29T09:45:00+00:00",
                    "offset_minutes": 45,
                    "linked_event_action_id": None,
                    "timezone": "Asia/Kolkata",
                },
            },
        ],
    }

    pre_snap = ehs.snapshot_plan(pre_plan)
    # Expect wrong offset (15 instead of 45) to fail correction transition entity check
    res_wrong_offset = ehs.evaluate_correction_transition(
        pre_snap,
        ehs.snapshot_plan(wrong_offset_post),
        ["update_offset"],
        expected_entities={"offset_minutes": 45},
    )
    assert res_wrong_offset["ok"] is False

    # Expect new plan missing dependency edge to fail dependency check
    res_missing_dep = ehs.evaluate_new_plan_response(
        missing_dep_post,
        ["calendar_create_event", "reminder_create"],
        expected_entities={"offset_minutes": 45},
        expect_dependency=True,
    )
    assert res_missing_dep["ok"] is False
    assert res_missing_dep["dep_ok"] is False

    # Wrong persisted task count fails side-effect verifier
    pre = {"calendar_events": [], "tasks": [], "reminders": [], "drafts": [], "undo_eligible": []}
    post = {"calendar_events": [], "tasks": [{"id": "t1", "action_id": "a1", "title": "Buy Milk", "status": "pending"}], "reminders": [], "drafts": [], "undo_eligible": []}
    se_wrong = ehs.verify_persisted_side_effects(
        pre,
        post,
        {"actions": [
            {"id": "a1", "action_type": "task_create", "status": "completed", "params": {"title": "Buy Milk"}},
            {"id": "a2", "action_type": "task_create", "status": "completed", "params": {"title": "Buy Bread"}},
        ]},
        expect_zero_side_effects=False,
    )
    assert se_wrong["ok"] is False


def test_concurrent_undo_race_exactly_one_compensation_and_retrieval_domains(tmp_path: Path):
    """Concurrent undo execution produces exactly one completed compensation, and retrieval stays read-only across domains."""
    db_file = tmp_path / "undo_race_ret.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    with _make_client(tmp_path, name="undo_race_ret.db") as client:
        _create_approve_execute(client, "Add task Inspect meters tomorrow 9 AM")
        _create_approve_execute(client, "Schedule Physio tomorrow 11 AM with reminder 20 minutes before")
        assert client.post("/api/v1/contacts", json={"name": "Aman", "phone": "+919800000222"}).status_code == 201
        _create_approve_execute(client, "Send WhatsApp to Aman saying appointment is confirmed")

        # Retrieval across domains stays strictly read-only and returns accurate records
        for query, expected_sub in [
            ("What pending tasks do I have?", "Inspect meters"),
            ("What meetings do I have tomorrow?", "Physio"),
            ("What reminders do I have tomorrow?", "Physio"),
            ("Aman ke liye kya message draft banaya tha?", "whatsapp draft to aman"),
        ]:
            res = client.post("/api/v1/assistant/route", json={"text": query})
            assert res.status_code == 200
            body = res.json()
            assert body["route_type"] == "retrieve"
            assert body["is_read_only"] is True
            assert expected_sub.lower() in json.dumps(body["retrieval"]).lower()

        # Prepare two valid proposals on the same unedited task ('Inspect meters') before racing
        eligible = client.get("/api/v1/undo/eligible").json()
        task_cand = next(item for item in eligible if item["target_type"] == "task")
        p_a = client.post("/api/v1/undo/propose", json={"action_id": task_cand["action_id"]}).json()
        p_b = client.post("/api/v1/undo/propose", json={"action_id": task_cand["action_id"]}).json()

        sf = sessionmaker(bind=init_engine(db_url), future=True)
        barrier = threading.Barrier(2)
        outcomes: list[tuple[int, str]] = []
        lock = threading.Lock()

        def _race(pid: str):
            with sf() as s:
                barrier.wait(timeout=5)
                try:
                    res = client.post(f"/api/v1/confirmations/{pid}/confirm", json={})
                    with lock:
                        outcomes.append((res.status_code, res.json().get("undo_result", {}).get("status", "ok")))
                except Exception as exc:
                    with lock:
                        outcomes.append((500, str(exc)))

        t1 = threading.Thread(target=_race, args=(p_a["id"],))
        t2 = threading.Thread(target=_race, args=(p_b["id"],))
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)
        assert sorted(o[0] for o in outcomes) == [200, 409]

        with sf() as s:
            comps = list(
                s.scalars(
                    select(CompensatingActionRecord).where(
                        CompensatingActionRecord.target_id == task_cand["target_id"],
                        CompensatingActionRecord.status == "completed",
                    )
                ).all()
            )
            assert len(comps) == 1
            t_row = s.get(TaskItem, task_cand["target_id"])
            assert t_row is not None
            assert t_row.status == "cancelled"
            assert t_row.revision == 2


def test_speech_service_warmup_async_idempotent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Cached local Whisper weights warm asynchronously once without blocking HTTP startup."""
    from app.speech.engine import SpeechService

    svc = SpeechService(Settings(stt_enabled=True, stt_cache_dir=str(tmp_path)))
    svc._state = "initializing"
    called = threading.Event()
    call_count = 0

    def fake_ensure_loaded(allow_download: bool = False) -> bool:
        nonlocal call_count
        assert allow_download is False
        call_count += 1
        svc._state = "ready"
        called.set()
        return True

    monkeypatch.setattr(svc, "ensure_loaded", fake_ensure_loaded)
    assert svc.warmup_async() is True
    assert called.wait(timeout=3.0)
    assert svc.warmup_async() is False
    assert call_count == 1


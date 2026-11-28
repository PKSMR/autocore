from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app, run_alembic_migrations
from app.persistence.database import init_engine


def _approve_and_execute(client: TestClient, plan: dict) -> dict:
    plan_id = plan["id"]
    ver = plan["current_version"]
    app_res = client.post(
        f"/api/v1/plans/{plan_id}/approve",
        json={"plan_version": ver, "decision": "approved"},
    )
    assert app_res.status_code == 200, app_res.text
    approved_plan = app_res.json()
    exec_res = client.post(
        f"/api/v1/plans/{plan_id}/execute",
        json={"plan_version": approved_plan["current_version"]},
    )
    assert exec_res.status_code == 200, exec_res.text
    return exec_res.json()


@pytest.mark.security
def test_stage_b_protected_demo_auth_on_all_new_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_url = f"sqlite:///{(tmp_path / 'stageb_auth.db').as_posix()}"
    monkeypatch.setenv("AUTOCORE_DATABASE_URL", db_url)
    monkeypatch.setenv("AUTOCORE_LLM_PROVIDER", "disabled")
    monkeypatch.setenv("AUTOCORE_STT_ENABLED", "false")
    monkeypatch.setenv("AUTOCORE_DEMO_ACCESS_TOKEN", "omega-demo-secret")
    monkeypatch.setenv("AUTOCORE_RATE_LIMIT_PER_MINUTE", "1000")
    get_settings.cache_clear()

    settings = Settings(
        database_url=db_url,
        llm_provider="disabled",
        stt_enabled=False,
        demo_access_token="omega-demo-secret",
        rate_limit_per_minute=1000,
    )
    init_engine(db_url)
    run_alembic_migrations(db_url)

    try:
        with TestClient(create_app(settings)) as client:
            protected_calls = [
                ("POST", "/api/v1/preferences/reset", {}),
                ("POST", "/api/v1/assistant/route", {"text": "daily briefing"}),
                ("GET", "/api/v1/briefing/daily", None),
                ("GET", "/api/v1/templates", None),
                ("POST", "/api/v1/templates", {"name": "Morning", "command_text": "Add task Walk"}),
                ("PATCH", "/api/v1/templates/tpl_missing", {"name": "Morning 2"}),
                ("DELETE", "/api/v1/templates/tpl_missing", None),
                ("POST", "/api/v1/templates/tpl_missing/invoke", {}),
                ("GET", "/api/v1/undo/eligible", None),
                ("POST", "/api/v1/undo", {"action_id": "act_missing"}),
                ("GET", "/api/v1/export/bundle", None),
                ("GET", "/api/v1/export/csv/contacts", None),
                ("POST", "/api/v1/import/preview", {"schema_version": "1.0"}),
                ("POST", "/api/v1/import/apply", {"schema_version": "1.0"}),
                ("POST", "/api/v1/calendar/check-conflicts", {"start_at_utc": "2026-12-01T10:00:00Z"}),
            ]
            for method, path, payload in protected_calls:
                if method == "GET":
                    res = client.get(path)
                elif method == "POST":
                    res = client.post(path, json=payload)
                elif method == "PATCH":
                    res = client.patch(path, json=payload)
                elif method == "DELETE":
                    res = client.delete(path)
                else:
                    raise AssertionError(method)
                assert res.status_code == 401, f"{method} {path} returned {res.status_code}"
                assert res.json()["error"]["code"] == "UNAUTHENTICATED"

            # Authenticate via cookie session
            login = client.post("/api/v1/auth/session", json={"token": "omega-demo-secret"})
            assert login.status_code == 200
            assert login.json()["authenticated"] is True

            assert client.get("/api/v1/templates").status_code == 200
            assert client.get("/api/v1/briefing/daily").status_code == 200
            assert client.get("/api/v1/undo/eligible").status_code == 200
            assert client.get("/api/v1/export/bundle").status_code == 200
            assert client.post("/api/v1/assistant/route", json={"text": "daily briefing"}).status_code == 200
    finally:
        get_settings.cache_clear()


@pytest.mark.integration
def test_stage_b_preferences_reset_and_contacts_aliases_pronunciation(client: TestClient):
    # 1. Default preferences have default_reminder_offset_minutes=None
    pref_get = client.get("/api/v1/preferences")
    assert pref_get.status_code == 200
    p0 = pref_get.json()
    assert p0["default_reminder_offset_minutes"] is None
    assert p0["default_event_duration_minutes"] == 60
    assert p0["ui_language"] == "en"
    assert p0["input_language"] == "auto"
    assert p0["assisted_mode"] is False
    assert p0["onboarding_completed"] is False
    assert p0["briefing_on_startup"] is False

    # 2. Update all Stage B preference fields
    pref_upd = client.patch(
        "/api/v1/preferences",
        json={
            "ui_language": "hi",
            "input_language": "hinglish",
            "assisted_mode": True,
            "onboarding_completed": True,
            "default_reminder_offset_minutes": 20,
            "default_event_duration_minutes": 45,
            "briefing_on_startup": True,
        },
    )
    assert pref_upd.status_code == 200
    p1 = pref_upd.json()
    assert p1["ui_language"] == "hi"
    assert p1["input_language"] == "hinglish"
    assert p1["assisted_mode"] is True
    assert p1["onboarding_completed"] is True
    assert p1["default_reminder_offset_minutes"] == 20
    assert p1["default_event_duration_minutes"] == 45
    assert p1["briefing_on_startup"] is True

    # Explicit user preference applies when command omits duration & offset
    interp = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Kal subah 10 baje doctor appointment add karo aur reminder laga dena"},
    )
    assert interp.status_code == 200
    interp_body = interp.json()
    assert interp_body["outcome"] == "plan_created"
    cal_a = next(a for a in interp_body["plan"]["actions"] if a["action_type"] == "calendar_create_event")
    rem_a = next(a for a in interp_body["plan"]["actions"] if a["action_type"] == "reminder_create")
    assert cal_a["params"]["duration_minutes"] == 45
    assert rem_a["params"]["offset_minutes"] == 20

    # 3. Reset preferences back to defaults
    reset_res = client.post("/api/v1/preferences/reset")
    assert reset_res.status_code == 200
    p2 = reset_res.json()
    assert p2["default_reminder_offset_minutes"] is None
    assert p2["default_event_duration_minutes"] == 60
    assert p2["ui_language"] == "en"
    assert p2["assisted_mode"] is False
    assert p2["onboarding_completed"] is False
    assert p2["briefing_on_startup"] is False

    # 4. Contacts pronunciation_hint + duplicate alias check
    c1_res = client.post(
        "/api/v1/contacts",
        json={
            "name": "Sunita Verma",
            "phone": "+919800000201",
            "relationship_label": "mom",
            "aliases": ["Maa", "Mummy"],
            "pronunciation_hint": "Sunita Ji",
        },
    )
    assert c1_res.status_code == 201
    c1 = c1_res.json()
    assert c1["pronunciation_hint"] == "Sunita Ji"
    assert c1["aliases"] == ["Maa", "Mummy"]

    dup_res = client.post(
        "/api/v1/contacts",
        json={"name": "Other Contact", "phone": "+919800000202", "aliases": ["mummy"]},
    )
    assert dup_res.status_code == 422
    assert dup_res.json()["error"]["code"] == "VALIDATION_ERROR"

    c2_res = client.post(
        "/api/v1/contacts",
        json={"name": "Dr. Meera Nair", "phone": "+919800000203", "aliases": ["Clinic"]},
    )
    assert c2_res.status_code == 201
    c2 = c2_res.json()

    dup_patch = client.patch(f"/api/v1/contacts/{c2['id']}", json={"aliases": ["Clinic", "Maa"]})
    assert dup_patch.status_code == 422

    ok_patch = client.patch(
        f"/api/v1/contacts/{c2['id']}",
        json={"pronunciation_hint": "Meera Nayar", "aliases": ["Clinic", "Physician"]},
    )
    assert ok_patch.status_code == 200
    assert ok_patch.json()["pronunciation_hint"] == "Meera Nayar"
    assert ok_patch.json()["aliases"] == ["Clinic", "Physician"]


@pytest.mark.integration
def test_stage_b_assistant_route_read_only_and_voice_auth_binding(client: TestClient):
    # Read-only navigation, retrieve, and briefing do not mutate plans
    r_nav = client.post("/api/v1/assistant/route", json={"text": "Open calendar"})
    assert r_nav.status_code == 200
    assert r_nav.json()["route_type"] == "navigate"
    assert r_nav.json()["is_read_only"] is True
    assert r_nav.json()["navigate"]["target"] == "calendar"

    r_ret = client.post("/api/v1/assistant/route", json={"text": "Mere pending tasks batao"})
    assert r_ret.status_code == 200
    assert r_ret.json()["route_type"] == "retrieve"
    assert r_ret.json()["is_read_only"] is True
    assert r_ret.json()["retrieval"]["query_type"] == "tasks"

    r_brief = client.post("/api/v1/assistant/route", json={"text": "daily briefing"})
    assert r_brief.status_code == 200
    assert r_brief.json()["route_type"] == "briefing"
    assert r_brief.json()["is_read_only"] is True
    assert "counts" in r_brief.json()["briefing"]

    assert client.get("/api/v1/plans").json() == []

    # Create a plan via /assistant/route
    r_create = client.post("/api/v1/assistant/route", json={"text": "Create task Buy Milk"})
    assert r_create.status_code == 200
    c_body = r_create.json()
    assert c_body["route_type"] == "plan_or_correction"
    plan = c_body["plan"]
    assert plan["status"] == "awaiting_approval"
    assert plan["explanation"] is not None

    # Generic affirmation without explicit_confirmation_context must NOT approve
    r_yes = client.post(
        "/api/v1/assistant/route",
        json={
            "text": "yes",
            "active_plan_id": plan["id"],
            "active_plan_version": plan["current_version"],
            "explicit_confirmation_context": False,
        },
    )
    assert r_yes.status_code == 200
    assert r_yes.json()["rejection_reason"] is not None
    assert client.get(f"/api/v1/plans/{plan['id']}").json()["status"] == "awaiting_approval"

    # Missing active_plan_version must fail strict binding
    r_missing_ver = client.post(
        "/api/v1/assistant/route",
        json={"text": "Plan approve karo", "active_plan_id": plan["id"]},
    )
    assert r_missing_ver.status_code == 422

    # Stale active_plan_version must return 409
    r_stale = client.post(
        "/api/v1/assistant/route",
        json={"text": "Plan approve karo", "active_plan_id": plan["id"], "active_plan_version": 99},
    )
    assert r_stale.status_code == 409
    assert r_stale.json()["error"]["code"] == "STALE_PLAN_VERSION"

    # Explicit approve_all bound to exact plan_id + version (non-mutating; issues ConfirmationProposal)
    r_app = client.post(
        "/api/v1/assistant/route",
        json={
            "text": "Plan approve karo",
            "active_plan_id": plan["id"],
            "active_plan_version": plan["current_version"],
        },
    )
    assert r_app.status_code == 200
    app_body = r_app.json()
    assert app_body["route_type"] == "voice_auth"
    assert app_body["is_read_only"] is True
    assert app_body["requires_confirmation"] is True
    assert app_body["voice_auth"]["decision"] == "approve_all"
    assert app_body["plan"]["status"] == "awaiting_approval"
    assert app_body["confirmation_proposal"] is not None

    c_app = client.post(
        f"/api/v1/confirmations/{app_body['confirmation_proposal']['id']}/confirm",
        json={},
    )
    assert c_app.status_code == 200
    assert c_app.json()["plan"]["status"] == "ready"  # approve & execute strictly separated

    # Explicit execute_plan bound to exact plan_id + version (non-mutating; issues ConfirmationProposal)
    r_exec = client.post(
        "/api/v1/assistant/route",
        json={
            "text": "Execute approved actions",
            "active_plan_id": plan["id"],
            "active_plan_version": c_app.json()["plan"]["current_version"],
        },
    )
    assert r_exec.status_code == 200
    exec_body = r_exec.json()
    assert exec_body["is_read_only"] is True
    assert exec_body["plan"]["status"] == "ready"
    assert exec_body["confirmation_proposal"] is not None

    c_exec = client.post(
        f"/api/v1/confirmations/{exec_body['confirmation_proposal']['id']}/confirm",
        json={},
    )
    assert c_exec.status_code == 200
    assert c_exec.json()["plan"]["status"] == "completed"

    # Undo route returns eligible candidate without mutating
    r_undo = client.post("/api/v1/assistant/route", json={"text": "undo last task"})
    assert r_undo.status_code == 200
    assert r_undo.json()["route_type"] == "undo"
    assert r_undo.json()["is_read_only"] is True
    assert len(r_undo.json()["undo_candidates"]) == 1


@pytest.mark.integration
def test_stage_b_record_editing_end_to_end_and_disambiguation(client: TestClient):
    # Seed 1 calendar event + reminder, and 2 tasks
    p_cal = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Tomorrow 10 AM Dentist appointment add karo, 30 min before reminder"},
    ).json()["plan"]
    _approve_and_execute(client, p_cal)

    p_other_cal = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Tomorrow 4 PM Team Sync meeting add karo", "force_new_plan": True},
    ).json()["plan"]
    _approve_and_execute(client, p_other_cal)

    p_t1 = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Create task Buy Groceries", "force_new_plan": True},
    ).json()["plan"]
    _approve_and_execute(client, p_t1)

    p_t2 = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Create task Buy Stationery", "force_new_plan": True},
    ).json()["plan"]
    _approve_and_execute(client, p_t2)

    tasks = client.get("/api/v1/tasks").json()
    t_groceries = next(t for t in tasks if t["title"] == "Buy Groceries")
    client.patch(f"/api/v1/tasks/{t_groceries['id']}", json={"status": "completed"})

    # 1. task_reopen (command -> plan -> approve -> execute)
    r_reopen = client.post(
        "/api/v1/commands/interpret",
        json={"text": "reopen task Buy Groceries", "force_new_plan": True},
    ).json()
    assert r_reopen["outcome"] == "plan_created"
    reopen_act = r_reopen["plan"]["actions"][0]
    assert reopen_act["action_type"] == "task_reopen"
    assert reopen_act["requires_confirmation"] is True
    assert "completed" in reopen_act["human_description"]
    assert reopen_act["metadata"]["record_edit"]["previous"]["status"] == "completed"
    _approve_and_execute(client, r_reopen["plan"])
    t_after_reopen = next(t for t in client.get("/api/v1/tasks").json() if t["id"] == t_groceries["id"])
    assert t_after_reopen["status"] == "pending"

    # 2. task_rename with disambiguation when multiple tasks match "Buy"
    r_ambig = client.post(
        "/api/v1/commands/interpret",
        json={"text": "rename task Buy to Buy Organic Groceries", "force_new_plan": True},
    ).json()
    assert r_ambig["outcome"] == "clarification_needed"
    clr = r_ambig["plan"]["pending_clarifications"][0]
    assert clr["field_name"] == "task_id"
    assert len(clr["options"]) == 2
    resolved_rename = client.post(
        f"/api/v1/plans/{r_ambig['plan']['id']}/clarifications/{clr['id']}/resolve",
        json={"plan_version": r_ambig["plan"]["current_version"], "selected_option_value": t_groceries["id"]},
    ).json()
    assert resolved_rename["pending_clarifications"] == []
    assert "Buy Groceries" in resolved_rename["actions"][0]["human_description"]
    assert "Buy Organic Groceries" in resolved_rename["actions"][0]["human_description"]
    _approve_and_execute(client, resolved_rename)
    t_renamed = next(t for t in client.get("/api/v1/tasks").json() if t["id"] == t_groceries["id"])
    assert t_renamed["title"] == "Buy Organic Groceries"

    # 3. calendar_reschedule into conflict with Team Sync (tomorrow 4 PM) -> populates conflicts & explanation
    r_resched_cal = client.post(
        "/api/v1/assistant/route",
        json={"text": "reschedule my dentist appointment to tomorrow 4 PM", "force_new_plan": True},
    ).json()
    assert r_resched_cal["route_type"] == "record_edit"
    cal_plan = r_resched_cal["plan"]
    cal_act = cal_plan["actions"][0]
    assert cal_act["action_type"] == "calendar_reschedule"
    assert len(cal_act["conflicts"]) == 1
    assert cal_act["conflict_warning"] is not None
    assert len(cal_plan["conflicts"]) == 1
    assert cal_plan["explanation"] is not None
    assert "from" in cal_act["human_description"] and "to" in cal_act["human_description"]
    _approve_and_execute(client, cal_plan)

    # 4. reminder_reschedule
    r_resched_rem = client.post(
        "/api/v1/commands/interpret",
        json={"text": "reschedule reminder Dentist Appointment to tomorrow 8 AM", "force_new_plan": True},
    ).json()
    assert r_resched_rem["outcome"] == "plan_created"
    assert r_resched_rem["plan"]["actions"][0]["action_type"] == "reminder_reschedule"
    _approve_and_execute(client, r_resched_rem["plan"])

    # 5. reminder_cancel
    r_cancel_rem = client.post(
        "/api/v1/commands/interpret",
        json={"text": "cancel reminder Dentist Appointment", "force_new_plan": True},
    ).json()
    assert r_cancel_rem["outcome"] == "plan_created"
    assert r_cancel_rem["plan"]["actions"][0]["action_type"] == "reminder_cancel"
    _approve_and_execute(client, r_cancel_rem["plan"])
    rems = client.get("/api/v1/reminders").json()
    assert any(r["status"] == "cancelled" for r in rems)


@pytest.mark.integration
def test_stage_b_calendar_conflicts_undo_idempotency_and_cancelled_filter(client: TestClient):
    p_ev = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Tomorrow 10 AM Cardiology Checkup add karo"},
    ).json()["plan"]
    exec_ev = _approve_and_execute(client, p_ev)
    cal_act = exec_ev["actions"][0]
    ev_id = cal_act["external_ref"]
    ev = client.get(f"/api/v1/calendar/events/{ev_id}").json()
    ev_start = datetime.fromisoformat(ev["start_at_utc"].replace("Z", "+00:00"))
    ev_end = datetime.fromisoformat(ev["end_at_utc"].replace("Z", "+00:00"))

    # Overlap check
    chk_overlap = client.post(
        "/api/v1/calendar/check-conflicts",
        json={
            "start_at_utc": (ev_start + timedelta(minutes=30)).isoformat(),
            "duration_minutes": 60,
            "timezone": "Asia/Kolkata",
        },
    ).json()
    assert chk_overlap["has_conflict"] is True
    assert len(chk_overlap["conflicts"]) == 1
    assert chk_overlap["conflicts"][0]["event_id"] == ev_id

    # Exclude self -> no conflict
    chk_excl = client.post(
        "/api/v1/calendar/check-conflicts",
        json={
            "start_at_utc": ev_start.isoformat(),
            "end_at_utc": ev_end.isoformat(),
            "exclude_event_id": ev_id,
        },
    ).json()
    assert chk_excl["has_conflict"] is False

    # Adjacent slot -> no conflict
    chk_adj = client.post(
        "/api/v1/calendar/check-conflicts",
        json={"start_at_utc": ev_end.isoformat(), "duration_minutes": 60},
    ).json()
    assert chk_adj["has_conflict"] is False

    # Undo eligible + execute undo + idempotent repeat
    elig = client.get("/api/v1/undo/eligible").json()
    assert any(item["action_id"] == cal_act["id"] for item in elig)

    u1 = client.post("/api/v1/undo", json={"action_id": cal_act["id"]})
    assert u1.status_code == 200
    assert u1.json()["status"] == "completed"

    u2 = client.post("/api/v1/undo", json={"action_id": cal_act["id"]})
    assert u2.status_code == 200
    assert u2.json()["status"] == "already_reverted"
    assert u2.json()["already_reverted"] is True

    # Default GET /calendar/events ignores cancelled; include_cancelled=true exposes status
    assert client.get("/api/v1/calendar/events").json() == []
    all_ev = client.get("/api/v1/calendar/events?include_cancelled=true").json()
    assert len(all_ev) == 1
    assert all_ev[0]["status"] == "cancelled"

    # Cancelled event no longer triggers conflict
    chk_after = client.post(
        "/api/v1/calendar/check-conflicts",
        json={"start_at_utc": ev_start.isoformat(), "duration_minutes": 60},
    ).json()
    assert chk_after["has_conflict"] is False


@pytest.mark.integration
def test_stage_b_briefing_templates_and_portability_endpoints(client: TestClient):
    # 1. Daily briefing endpoint
    brief = client.get("/api/v1/briefing/daily?language=en")
    assert brief.status_code == 200
    assert "counts" in brief.json()
    assert "summary_en" in brief.json() and "summary_hi" in brief.json()

    # 2. Templates CRUD + non-auto-executing fresh plan invocation
    tpl_res = client.post(
        "/api/v1/templates",
        json={
            "name": "Daily Walk",
            "command_text": "Create task Evening walk",
            "description": "Routine health task",
            "preferred_language": "en",
            "recurrence_rule": "daily",
            "recurrence_interval": 1,
            "recurrence_count": 7,
        },
    )
    assert tpl_res.status_code == 201
    tpl = tpl_res.json()
    assert len(client.get("/api/v1/templates").json()) == 1

    upd_tpl = client.patch(
        f"/api/v1/templates/{tpl['id']}",
        json={"name": "Evening Walk", "recurrence_rule": "weekly", "recurrence_interval": 2},
    )
    assert upd_tpl.status_code == 200
    assert upd_tpl.json()["name"] == "Evening Walk"

    inv1 = client.post(f"/api/v1/templates/{tpl['id']}/invoke", json={})
    inv2 = client.post(f"/api/v1/templates/{tpl['id']}/invoke", json={})
    assert inv1.status_code == 200 and inv2.status_code == 200
    p1 = inv1.json()["plan"]
    p2 = inv2.json()["plan"]
    assert p1["id"] != p2["id"]
    assert p1["status"] == "awaiting_approval"
    assert p2["status"] == "awaiting_approval"
    # Approving p1 must NOT approve p2
    _approve_and_execute(client, p1)
    assert client.get(f"/api/v1/plans/{p2['id']}").json()["status"] == "awaiting_approval"

    del_tpl = client.delete(f"/api/v1/templates/{tpl['id']}")
    assert del_tpl.status_code == 204
    assert client.get("/api/v1/templates").json() == []

    # 3. Export CSV formula-injection defense + JSON bundle + Import preview/apply
    client.post(
        "/api/v1/contacts",
        json={"name": "=cmd|' /C calc'!A0", "phone": "+919800000301", "aliases": ["test"]},
    )
    p_task = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Create task +SUM(A1:A2)", "force_new_plan": True},
    ).json()["plan"]
    _approve_and_execute(client, p_task)

    csv_contacts = client.get("/api/v1/export/csv/contacts")
    assert csv_contacts.status_code == 200
    assert "text/csv" in csv_contacts.headers["content-type"]
    rows = list(csv.reader(io.StringIO(csv_contacts.text)))
    assert rows[1][1].startswith("'=")
    assert rows[1][2].startswith("'+91")

    csv_tasks = client.get("/api/v1/export/csv/tasks")
    assert csv_tasks.status_code == 200
    task_rows = list(csv.reader(io.StringIO(csv_tasks.text)))
    assert any(r[1].startswith("'+") for r in task_rows[1:])

    bundle_res = client.get("/api/v1/export/bundle")
    assert bundle_res.status_code == 200
    bundle = bundle_res.json()
    assert bundle["schema_version"] == "1.0"
    assert len(bundle["contacts"]) == 1

    # Add a new task to bundle and test preview + apply
    bundle_mod = dict(bundle)
    bundle_mod["tasks"] = list(bundle["tasks"]) + [
        {"title": "Imported Task", "timezone": "Asia/Kolkata", "status": "pending"}
    ]
    bundle_mod["contacts"] = [
        {**bundle["contacts"][0], "relationship_label": "friend"}
    ]

    prev_res = client.post("/api/v1/import/preview", json=bundle_mod)
    assert prev_res.status_code == 200
    prev = prev_res.json()
    assert prev["valid"] is True
    assert prev["counts"]["contacts"]["duplicates"] == 1
    assert prev["counts"]["tasks"]["new"] == 1

    # Preview must not mutate tasks
    assert not any(t["title"] == "Imported Task" for t in client.get("/api/v1/tasks").json())

    # Apply with replace_existing=false
    app_skip = client.post("/api/v1/import/apply?replace_existing=false", json=bundle_mod)
    assert app_skip.status_code == 200
    assert app_skip.json()["skipped"]["contacts"] == 1
    assert app_skip.json()["created"]["tasks"] == 1
    assert any(t["title"] == "Imported Task" for t in client.get("/api/v1/tasks").json())

    # Apply with replace_existing=true updates existing contact
    app_rep = client.post("/api/v1/import/apply?replace_existing=true", json=bundle_mod)
    assert app_rep.status_code == 200
    assert app_rep.json()["updated"]["contacts"] == 1
    assert client.get("/api/v1/contacts").json()[0]["relationship_label"] == "friend"

    # Strict timezone validation returns 422 on invalid IANA timezone
    bad_tz = client.patch("/api/v1/preferences", json={"timezone": "Mars/Olympus"})
    assert bad_tz.status_code == 422
    assert client.get("/api/v1/briefing/daily?timezone=Mars/Olympus").status_code == 422

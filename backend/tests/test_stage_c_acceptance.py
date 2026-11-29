from __future__ import annotations

import csv
import io
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.intelligence.llm_adapter import get_intelligence_service
from app.main import create_app, run_alembic_migrations
from app.persistence.database import dispose_engine, init_engine


def _make_app(tmp_path: Path, name: str = "stage_c.db", **kwargs):
    db_path = tmp_path / name
    db_url = f"sqlite:///{db_path.as_posix()}"
    defaults = {
        "database_url": db_url,
        "llm_provider": "disabled",
        "stt_enabled": False,
        "rate_limit_per_minute": 1000,
    }
    defaults.update(kwargs)
    settings = Settings(**defaults)
    init_engine(db_url)
    run_alembic_migrations(db_url)
    return create_app(settings), db_url, settings


def _approve_and_execute(client: TestClient, plan: dict) -> dict:
    plan_id = plan["id"]
    ver = plan["current_version"]
    app_res = client.post(
        f"/api/v1/plans/{plan_id}/approve",
        json={"plan_version": ver, "decision": "approved"},
    )
    assert app_res.status_code == 200, app_res.text
    approved = app_res.json()
    assert approved["status"] == "ready"
    exec_res = client.post(
        f"/api/v1/plans/{plan_id}/execute",
        json={"plan_version": approved["current_version"]},
    )
    assert exec_res.status_code == 200, exec_res.text
    return exec_res.json()


def _seed_standard_contacts(client: TestClient) -> dict[str, dict]:
    contacts = {}
    for payload in (
        {
            "name": "Aman Verma",
            "phone": "+919800000101",
            "email": "aman.verma@example.com",
            "relationship_label": "son",
            "aliases": ["aman", "beta"],
        },
        {
            "name": "Rahul Sharma",
            "phone": "+919800000102",
            "email": "rahul.sharma@example.com",
            "relationship_label": "friend",
            "aliases": ["sharma"],
        },
        {
            "name": "Rahul Kapoor",
            "phone": "+919800000105",
            "email": "rahul.kapoor@example.com",
            "relationship_label": "colleague",
            "aliases": ["kapoor"],
        },
        {
            "name": "Sunita Verma",
            "phone": "+919800000106",
            "email": "sunita.verma@example.com",
            "relationship_label": "mother",
            "aliases": ["Maa", "Mummy"],
            "pronunciation_hint": "Sunita Ji",
        },
    ):
        res = client.post("/api/v1/contacts", json=payload)
        assert res.status_code == 201, res.text
        body = res.json()
        contacts[body["name"]] = body
    return contacts


@pytest.mark.integration
def test_scenarios_a_b_c_d_e_f_planning_corrections_and_clarifications(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("AUTOCORE_RATE_LIMIT_PER_MINUTE", "1000")
    get_settings.cache_clear()
    app, _, _ = _make_app(tmp_path, "scenarios_af.db")
    try:
        with TestClient(app) as client:
            contacts = _seed_standard_contacts(client)

            # Scenario A: Compound planning + dependency graph + prepared draft honesty
            r_a = client.post(
                "/api/v1/commands/interpret",
                json={
                    "text": "Tomorrow 10 AM dentist appointment add karo, 30 min pehle reminder lagao, aur Aman ko WhatsApp par bata do",
                    "timezone": "Asia/Kolkata",
                },
            )
            assert r_a.status_code == 200, r_a.text
            body_a = r_a.json()
            assert body_a["outcome"] == "plan_created"
            plan_a = body_a["plan"]
            sid = plan_a["session_id"]
            types_a = [a["action_type"] for a in plan_a["actions"]]
            assert set(types_a) == {"calendar_create_event", "reminder_create", "whatsapp_prepare"}
            cal_a = next(a for a in plan_a["actions"] if a["action_type"] == "calendar_create_event")
            rem_a = next(a for a in plan_a["actions"] if a["action_type"] == "reminder_create")
            wa_a = next(a for a in plan_a["actions"] if a["action_type"] == "whatsapp_prepare")
            assert cal_a["id"] in rem_a["depends_on"]
            assert rem_a["params"]["offset_minutes"] == 30
            assert cal_a["id"] in wa_a["data_dependencies"]
            assert wa_a["params"]["contact_id"] == contacts["Aman Verma"]["id"]

            # Scenario B: Contextual correction + stale version 409
            r_b = client.post(
                "/api/v1/commands/interpret",
                json={"text": "Actually 11 AM kar do", "session_id": sid, "timezone": "Asia/Kolkata"},
            )
            assert r_b.status_code == 200, r_b.text
            assert r_b.json()["outcome"] == "plan_updated"
            plan_b = r_b.json()["plan"]
            assert plan_b["current_version"] == 2
            stale_approve = client.post(
                f"/api/v1/plans/{plan_b['id']}/approve",
                json={"plan_version": 1, "decision": "approved"},
            )
            assert stale_approve.status_code == 409
            assert stale_approve.json()["error"]["code"] == "STALE_PLAN_VERSION"

            # Scenario D: Recipient replacement in active plan
            r_d = client.post(
                "/api/v1/commands/interpret",
                json={
                    "text": "Send the WhatsApp message to Rahul Sharma instead of Aman",
                    "session_id": sid,
                    "timezone": "Asia/Kolkata",
                },
            )
            assert r_d.status_code == 200, r_d.text
            plan_d = r_d.json()["plan"]
            assert plan_d["current_version"] == 3
            wa_d = next(a for a in plan_d["actions"] if a["action_type"] == "whatsapp_prepare")
            assert "Rahul" in (wa_d["params"].get("recipient_name") or wa_d["params"].get("recipient_query") or "")

            # Scenario E: Add action to active plan ("Also export an ICS file for it")
            r_e = client.post(
                "/api/v1/commands/interpret",
                json={"text": "Also export an ICS file for it", "session_id": sid, "timezone": "Asia/Kolkata"},
            )
            assert r_e.status_code == 200, r_e.text
            plan_e = r_e.json()["plan"]
            assert plan_e["current_version"] == 4
            assert "calendar_export_ics" in [a["action_type"] for a in plan_e["actions"]]

            executed_e = _approve_and_execute(client, plan_e)
            by_type = {a["action_type"]: a for a in executed_e["actions"]}
            assert by_type["calendar_create_event"]["status"] == "completed"
            assert by_type["reminder_create"]["status"] == "completed"
            # Prepared drafts and ICS exports stay awaiting_user_action (never reported as externally sent/booked)
            assert by_type["calendar_export_ics"]["status"] == "awaiting_user_action"
            assert by_type["whatsapp_prepare"]["status"] == "awaiting_user_action"

            # Scenario C: Explicit exclusion / negation (must not add reminder or ICS)
            r_c = client.post(
                "/api/v1/commands/interpret",
                json={
                    "text": "Add a 5:00 PM gym session today to my calendar, without setting any reminder or exporting an ICS file.",
                    "force_new_plan": True,
                    "timezone": "Asia/Kolkata",
                },
            )
            assert r_c.status_code == 200, r_c.text
            assert [a["action_type"] for a in r_c.json()["plan"]["actions"]] == ["calendar_create_event"]

            # Scenario F: AM/PM meridiem clarification & resolution
            r_f = client.post(
                "/api/v1/commands/interpret",
                json={"text": "Kal 7 baje meeting add karo", "force_new_plan": True, "timezone": "Asia/Kolkata"},
            )
            assert r_f.status_code == 200, r_f.text
            body_f = r_f.json()
            assert body_f["outcome"] == "clarification_needed"
            plan_f = body_f["plan"]
            clr = next(c for c in plan_f["pending_clarifications"] if c["field_name"] == "meridiem")
            pm_opt = next(o for o in clr["options"] if o["value"].lower() == "pm")
            res_f = client.post(
                f"/api/v1/plans/{plan_f['id']}/clarifications/{clr['id']}/resolve",
                json={"plan_version": plan_f["current_version"], "selected_option_value": pm_opt["value"]},
            )
            assert res_f.status_code == 200, res_f.text
            resolved_f = res_f.json()
            assert resolved_f["pending_clarifications"] == []
            done_f = _approve_and_execute(client, resolved_f)
            assert done_f["status"] == "completed"
    finally:
        dispose_engine()
        get_settings.cache_clear()


@pytest.mark.integration
def test_scenarios_g_h_i_j_k_l_m_n_stage_b_workflows(tmp_path: Path):
    get_settings.cache_clear()
    app, _, _ = _make_app(tmp_path, "scenarios_gn.db")
    try:
        with TestClient(app) as client:
            contacts = _seed_standard_contacts(client)

            # Scenario J: Alias resolution (unique alias) + multi-contact ambiguity clarification
            r_alias = client.post(
                "/api/v1/commands/interpret",
                json={"text": "Maa ko WhatsApp par bata do ki clinic pahunch gayi", "force_new_plan": True},
            )
            assert r_alias.status_code == 200
            assert r_alias.json()["outcome"] == "plan_created"
            wa_alias = r_alias.json()["plan"]["actions"][0]
            assert wa_alias["params"]["contact_id"] == contacts["Sunita Verma"]["id"]

            r_ambig = client.post(
                "/api/v1/commands/interpret",
                json={"text": "Email Rahul about blood test", "force_new_plan": True},
            )
            assert r_ambig.status_code == 200
            assert r_ambig.json()["outcome"] == "clarification_needed"
            clr_contact = r_ambig.json()["plan"]["pending_clarifications"][0]
            assert clr_contact["field_name"] == "contact_id"
            res_contact = client.post(
                f"/api/v1/plans/{r_ambig.json()['plan']['id']}/clarifications/{clr_contact['id']}/resolve",
                json={
                    "plan_version": r_ambig.json()["plan"]["current_version"],
                    "selected_option_value": contacts["Rahul Kapoor"]["id"],
                },
            )
            assert res_contact.status_code == 200
            assert res_contact.json()["actions"][0]["params"]["contact_id"] == contacts["Rahul Kapoor"]["id"]

            # Scenario G: Voice authorization strict approve/execute separation
            p_g = client.post(
                "/api/v1/commands/interpret",
                json={"text": "Create task Buy Vitamins", "force_new_plan": True},
            ).json()["plan"]
            r_bare_yes = client.post(
                "/api/v1/assistant/route",
                json={
                    "text": "yes",
                    "active_plan_id": p_g["id"],
                    "active_plan_version": p_g["current_version"],
                    "explicit_confirmation_context": False,
                },
            )
            assert r_bare_yes.status_code == 200
            assert r_bare_yes.json()["rejection_reason"] is not None

            r_combined = client.post(
                "/api/v1/assistant/route",
                json={
                    "text": "Approve and execute the plan",
                    "active_plan_id": p_g["id"],
                    "active_plan_version": p_g["current_version"],
                },
            )
            assert r_combined.status_code == 200
            assert r_combined.json()["voice_auth"]["decision"] == "rejected"
            assert r_combined.json()["voice_auth"]["approve_execute_separated"] is True

            r_app = client.post(
                "/api/v1/assistant/route",
                json={
                    "text": "Plan approve karo",
                    "active_plan_id": p_g["id"],
                    "active_plan_version": p_g["current_version"],
                },
            )
            assert r_app.status_code == 200
            assert r_app.json()["is_read_only"] is True
            assert r_app.json()["plan"]["status"] == "awaiting_approval"
            prop_app = r_app.json()["confirmation_proposal"]
            assert prop_app is not None
            c_app = client.post(f"/api/v1/confirmations/{prop_app['id']}/confirm", json={})
            assert c_app.status_code == 200
            assert c_app.json()["plan"]["status"] == "ready"

            r_exec = client.post(
                "/api/v1/assistant/route",
                json={
                    "text": "Execute approved actions",
                    "active_plan_id": p_g["id"],
                    "active_plan_version": c_app.json()["plan"]["current_version"],
                },
            )
            assert r_exec.status_code == 200
            assert r_exec.json()["is_read_only"] is True
            assert r_exec.json()["plan"]["status"] == "ready"
            prop_exec = r_exec.json()["confirmation_proposal"]
            assert prop_exec is not None
            c_exec = client.post(f"/api/v1/confirmations/{prop_exec['id']}/confirm", json={})
            assert c_exec.status_code == 200
            assert c_exec.json()["plan"]["status"] == "completed"

            # Scenario I: Calendar conflict detection (non-blocking warning)
            p_ev1 = client.post(
                "/api/v1/commands/interpret",
                json={"text": "Tomorrow 10 AM Cardiology Checkup add karo, 30 min pehle reminder lagao", "force_new_plan": True},
            ).json()["plan"]
            exec_ev1 = _approve_and_execute(client, p_ev1)
            cal_act = next(a for a in exec_ev1["actions"] if a["action_type"] == "calendar_create_event")

            r_conflict = client.post(
                "/api/v1/commands/interpret",
                json={"text": "Tomorrow 10:30 AM Vendor Call add karo", "force_new_plan": True},
            )
            assert r_conflict.status_code == 200
            c_plan = r_conflict.json()["plan"]
            assert len(c_plan["conflicts"]) >= 1
            assert c_plan["actions"][0]["conflict_warning"] is not None

            # Scenario H & N: Read-only retrieval, briefing, navigation & quoted-text immunity
            plans_before_ro = len(client.get("/api/v1/plans").json())
            r_ret = client.post("/api/v1/assistant/route", json={"text": "Mere pending tasks batao"})
            assert r_ret.status_code == 200
            assert r_ret.json()["route_type"] == "retrieve"
            assert r_ret.json()["is_read_only"] is True
            assert r_ret.json()["retrieval"]["total_count"] >= 1

            r_brief = client.post("/api/v1/assistant/route", json={"text": "daily briefing"})
            assert r_brief.status_code == 200
            assert r_brief.json()["route_type"] == "briefing"
            assert r_brief.json()["is_read_only"] is True

            r_nav = client.post("/api/v1/assistant/route", json={"text": "Open calendar"})
            assert r_nav.status_code == 200
            assert r_nav.json()["route_type"] == "navigate"
            assert r_nav.json()["navigate"]["target"] == "calendar"
            assert len(client.get("/api/v1/plans").json()) == plans_before_ro

            r_quoted = client.post("/api/v1/assistant/route", json={"text": 'Message Aman "open calendar"'})
            assert r_quoted.status_code == 200
            assert r_quoted.json()["route_type"] == "plan_or_correction"
            assert r_quoted.json()["plan"]["actions"][0]["action_type"] == "whatsapp_prepare"

            # Scenario K: Templates CRUD & non-auto-executing fresh plan invocation
            tpl = client.post(
                "/api/v1/templates",
                json={"name": "Morning Walk", "command_text": "Create task Morning Walk", "recurrence_rule": "daily"},
            ).json()
            inv = client.post(f"/api/v1/templates/{tpl['id']}/invoke", json={})
            assert inv.status_code == 200
            assert inv.json()["plan"]["status"] == "awaiting_approval"

            # Scenario L: Record editing (task_rename + calendar_reschedule)
            r_rename = client.post(
                "/api/v1/assistant/route",
                json={"text": "rename task Buy Vitamins to Buy Vitamin D", "force_new_plan": True},
            )
            assert r_rename.status_code == 200
            assert r_rename.json()["route_type"] == "record_edit"
            _approve_and_execute(client, r_rename.json()["plan"])
            assert any(t["title"] == "Buy Vitamin D" for t in client.get("/api/v1/tasks").json())

            # Scenario M: Bounded compensating undo + idempotency
            undo_res = client.post(
                "/api/v1/undo",
                json={"action_id": cal_act["id"], "cancel_linked_reminders": True},
            )
            assert undo_res.status_code == 200
            assert undo_res.json()["status"] == "completed"
            undo_repeat = client.post("/api/v1/undo", json={"action_id": cal_act["id"]})
            assert undo_repeat.status_code == 200
            assert undo_repeat.json()["already_reverted"] is True
            assert client.get("/api/v1/calendar/events").json() == []
    finally:
        dispose_engine()
        get_settings.cache_clear()


@pytest.mark.integration
def test_scenarios_o_p_q_r_s_t_auth_concurrency_fallback_persistence_portability_security(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    get_settings.cache_clear()

    # Scenario T: Zero-secret startup, diagnostics disabled, security headers
    app_diag_off, _, _ = _make_app(tmp_path, "diag_off.db", expose_diagnostics=False)
    with TestClient(app_diag_off) as c_off:
        for path in ("/docs", "/redoc", "/openapi.json", "/harness"):
            assert c_off.get(path).status_code == 404
        h = c_off.get("/api/v1/health")
        assert h.status_code == 200
        assert set(h.json().keys()) == {"status", "app", "version"}
        assert h.headers.get("X-Frame-Options") == "DENY"
        assert h.headers.get("X-Content-Type-Options") == "nosniff"
    dispose_engine()

    # Scenario O: Protected demo auth + ICS + speech upload + logout
    token = "stage-c-acceptance-secret"
    app_auth, db_url_auth, _ = _make_app(tmp_path, "auth_o.db", demo_access_token=token)
    with TestClient(app_auth) as c_auth:
        assert c_auth.get("/api/v1/capabilities").status_code == 401
        assert c_auth.post("/api/v1/assistant/route", json={"text": "daily briefing"}).status_code == 401
        login = c_auth.post("/api/v1/auth/session", json={"token": token})
        assert login.status_code == 200 and login.json()["authenticated"] is True

        p_ics = c_auth.post(
            "/api/v1/commands/interpret",
            json={"text": "Tomorrow 9 AM eye checkup add karo"},
        ).json()["plan"]
        _approve_and_execute(c_auth, p_ics)
        ev_id = c_auth.get("/api/v1/calendar/events").json()[0]["id"]
        ics = c_auth.get(f"/api/v1/calendar/events/{ev_id}/ics")
        assert ics.status_code == 200
        assert "BEGIN:VCALENDAR" in ics.text

        stt = c_auth.post(
            "/api/v1/speech/transcribe",
            headers={"Content-Type": "audio/wav"},
            content=b"RIFF\x00\x00\x00\x00WAVEfmt " + b"\x00" * 100,
        )
        assert stt.status_code == 200
        assert stt.json()["status"] == "model_unavailable"

        # Scenario S: JSON bundle + CSV formula-injection neutralization + import preview/apply
        c_auth.post(
            "/api/v1/contacts",
            json={"name": "=cmd|' /C calc'!A0", "phone": "+919800000333", "aliases": ["danger"]},
        )
        p_ftask = c_auth.post(
            "/api/v1/commands/interpret",
            json={"text": "Create task +SUM(A1:A2)", "force_new_plan": True},
        ).json()["plan"]
        _approve_and_execute(c_auth, p_ftask)
        csv_c = c_auth.get("/api/v1/export/csv/contacts")
        rows = list(csv.reader(io.StringIO(csv_c.text)))
        assert rows[1][1].startswith("'=")
        bundle = c_auth.get("/api/v1/export/bundle").json()
        assert bundle["schema_version"] == "1.0"
        prev = c_auth.post("/api/v1/import/preview", json=bundle)
        assert prev.status_code == 200 and prev.json()["valid"] is True

        # Scenario P: Concurrent write decoupling & double-execute idempotency
        svc = get_intelligence_service()
        entered = threading.Event()
        release = threading.Event()
        orig_interp = svc.interpret

        def _slow(*args, **kwargs):
            entered.set()
            release.wait(timeout=5.0)
            return orig_interp(*args, **kwargs)

        monkeypatch.setattr(svc, "interpret", _slow)
        with ThreadPoolExecutor(max_workers=2) as pool:
            fut = pool.submit(
                c_auth.post,
                "/api/v1/commands/interpret",
                json={"text": "Create task Concurrent Check", "force_new_plan": True},
            )
            assert entered.wait(timeout=2.0)
            t0 = time.perf_counter()
            c_write = c_auth.post("/api/v1/contacts", json={"name": "Fast Write", "phone": "+919800000444"})
            assert c_write.status_code == 201
            assert time.perf_counter() - t0 < 1.5
            release.set()
            assert fut.result(timeout=5.0).status_code == 200
        monkeypatch.setattr(svc, "interpret", orig_interp)

        p_once = c_auth.post(
            "/api/v1/commands/interpret",
            json={"text": "Create task Execute Only Once", "force_new_plan": True},
        ).json()["plan"]
        c_auth.post(f"/api/v1/plans/{p_once['id']}/approve", json={"plan_version": 1, "decision": "approved"})
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(c_auth.post, f"/api/v1/plans/{p_once['id']}/execute", json={"plan_version": 1})
            f2 = pool.submit(c_auth.post, f"/api/v1/plans/{p_once['id']}/execute", json={"plan_version": 1})
            assert f1.result(timeout=5.0).status_code == 200
            assert f2.result(timeout=5.0).status_code == 200
        once_tasks = [t for t in c_auth.get("/api/v1/tasks").json() if t["title"] == "Execute Only Once"]
        assert len(once_tasks) == 1

        # Logout revokes session
        assert c_auth.post("/api/v1/auth/logout").status_code == 200
        assert c_auth.get("/api/v1/capabilities").status_code == 401
    dispose_engine()

    # Scenario Q: LLM-down deterministic fallback recovery
    app_llm_down, db_persist_url, _ = _make_app(
        tmp_path,
        "persist_q_r.db",
        llm_provider="llama_server",
        llm_base_url="http://127.0.0.1:59999",
        llm_timeout_seconds=0.5,
    )
    with TestClient(app_llm_down) as c_q:
        c_q.patch("/api/v1/preferences", json={"ui_language": "hi", "default_event_duration_minutes": 45})
        c_q.post("/api/v1/templates", json={"name": "Saved Routine", "command_text": "Create task Stretch"})
        r_q = c_q.post(
            "/api/v1/commands/interpret",
            json={"text": "Tomorrow 11 AM Dentist Visit add karo"},
        )
        assert r_q.status_code == 200
        plan_q = r_q.json()["plan"]
        assert plan_q["interpretation_mode"] == "deterministic_fallback"
        _approve_and_execute(c_q, plan_q)
    dispose_engine()

    # Scenario R: SQLite persistence across app restart
    init_engine(db_persist_url)
    app_restart = create_app(Settings(database_url=db_persist_url, llm_provider="disabled", stt_enabled=False))
    try:
        with TestClient(app_restart) as c_r:
            prefs_r = c_r.get("/api/v1/preferences").json()
            assert prefs_r["ui_language"] == "hi"
            assert prefs_r["default_event_duration_minutes"] == 45
            assert len(c_r.get("/api/v1/templates").json()) == 1
            assert len(c_r.get("/api/v1/calendar/events").json()) == 1
            assert len(c_r.get("/api/v1/history").json()) == 1
    finally:
        dispose_engine()
        get_settings.cache_clear()

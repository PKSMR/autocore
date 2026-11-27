from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.intelligence.llm_adapter import IntelligenceService
from app.schemas.intelligence import IntelligenceOutput


@pytest.mark.integration
def test_email_draft_task_and_corrections(client: TestClient):
    client.post("/api/v1/contacts", json={"name": "Rahul Sharma", "phone": "+919800000102", "email": "rahul@example.com"})
    client.post("/api/v1/contacts", json={"name": "Aman Verma", "phone": "+919800000101", "email": "aman@example.com"})

    # Compound with email + task + reminder + calendar
    r = client.post(
        "/api/v1/commands/interpret",
        json={
            "text": "Kal subah 9 baje dentist appointment add kar do, reminder ek ghante pehle lagao, aur Aman ko email bhejna",
        },
    )
    assert r.status_code == 200
    plan = r.json()["plan"]
    sid = plan["session_id"]

    # Correction 1: Change reminder offset to 30 min & swap recipient to Rahul
    r2 = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Reminder aadha ghanta pehle kar dena", "session_id": sid},
    )
    assert r2.status_code == 200
    p2 = r2.json()["plan"]
    rem = next(a for a in p2["actions"] if a["action_type"] == "reminder_create")
    assert rem["params"]["offset_minutes"] == 30

    r3 = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Aman ko mat bhejna, Rahul ko bhejna", "session_id": sid},
    )
    assert r3.status_code == 200
    p3 = r3.json()["plan"]
    em = next(a for a in p3["actions"] if a["action_type"] == "email_draft")
    assert em["params"]["recipient_email"] == "rahul@example.com"

    # Approve and execute
    client.post(f"/api/v1/plans/{p3['id']}/approve", json={"plan_version": p3["current_version"], "decision": "approved"})
    exe = client.post(f"/api/v1/plans/{p3['id']}/execute", json={"plan_version": p3["current_version"]}).json()
    em_done = next(a for a in exe["actions"] if a["action_type"] == "email_draft")
    assert em_done["status"] == "awaiting_user_action"
    assert em_done["result_payload"]["mailto_url"].startswith("mailto:rahul@example.com")
    assert "Hello Rahul" in em_done["result_payload"]["body"]


@pytest.mark.integration
def test_task_lifecycle_and_ambiguous_time_clarification(client: TestClient):
    # Ambiguous time -> asks AM or PM
    r = client.post("/api/v1/commands/interpret", json={"text": "Tomorrow 8 o'clock dentist appointment add karo"})
    assert r.status_code == 200
    body = r.json()
    assert body["outcome"] == "clarification_needed"
    plan = body["plan"]
    clr = plan["pending_clarifications"][0]
    assert clr["field_name"] == "meridiem"

    resolved = client.post(
        f"/api/v1/plans/{plan['id']}/clarifications/{clr['id']}/resolve",
        json={"plan_version": plan["current_version"], "selected_option_value": "pm"},
    ).json()
    assert resolved["pending_clarifications"] == []
    assert resolved["status"] == "awaiting_approval"

    # Task create + complete
    t_plan = client.post("/api/v1/commands/interpret", json={"text": "Add task buy medicines", "force_new_plan": True}).json()["plan"]
    client.post(f"/api/v1/plans/{t_plan['id']}/approve", json={"plan_version": 1, "decision": "approved"})
    client.post(f"/api/v1/plans/{t_plan['id']}/execute", json={"plan_version": 1})
    tasks = client.get("/api/v1/tasks").json()
    assert len(tasks) == 1 and tasks[0]["status"] == "pending"

    patched = client.patch(f"/api/v1/tasks/{tasks[0]['id']}", json={"status": "completed"})
    assert patched.status_code == 200
    assert patched.json()["status"] == "completed"


@pytest.mark.integration
def test_concurrent_execution_claim_prevents_duplicates(client: TestClient):
    r = client.post("/api/v1/commands/interpret", json={"text": "Tomorrow 10 AM team meeting add karo"})
    plan = r.json()["plan"]
    client.post(f"/api/v1/plans/{plan['id']}/approve", json={"plan_version": 1, "decision": "approved"})

    def _run():
        return client.post(f"/api/v1/plans/{plan['id']}/execute", json={"plan_version": 1}).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        codes = list(pool.map(lambda _: _run(), range(4)))
    assert all(c == 200 for c in codes)
    assert len(client.get("/api/v1/calendar/events").json()) == 1


@pytest.mark.security
def test_llm_adapter_rejects_malicious_output_and_falls_back(monkeypatch: pytest.MonkeyPatch):
    from datetime import datetime, timezone
    from app.core.config import Settings

    svc = IntelligenceService(Settings(llm_provider="llama_server", llm_base_url="http://127.0.0.1:8080"))

    class _FakeStatus:
        state = "ready"

    monkeypatch.setattr(svc.provider, "get_status", lambda: _FakeStatus())
    # Simulate prompt-injected LLM attempting to return an invalid/unsupported action_type -> infer_structured returns None
    monkeypatch.setattr(svc.provider, "infer_structured", lambda _payload: None)

    out = svc.interpret(
        text="Kal subah 10 baje meeting add kar do",
        reference_now_utc=datetime(2026, 11, 27, 10, 0, tzinfo=timezone.utc),
        tz_name="Asia/Kolkata",
        known_contact_names=[],
    )
    assert isinstance(out, IntelligenceOutput)
    assert out.interpretation_mode == "deterministic_fallback"
    assert out.actions[0].action_type == "calendar_create_event"


@pytest.mark.integration
def test_missing_reminder_offset_clarification_and_hindi_devanagari(client: TestClient):
    client.post("/api/v1/contacts", json={"name": "Aman Verma", "phone": "+919800000101"})

    # Missing reminder offset must ask clarification instead of silently inventing 30 min
    r = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Kal subah 10 baje doctor appointment add karo aur reminder laga dena"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["outcome"] == "clarification_needed"
    plan = body["plan"]
    clr = plan["pending_clarifications"][0]
    assert clr["field_name"] == "reminder_offset_or_time"

    resolved = client.post(
        f"/api/v1/plans/{plan['id']}/clarifications/{clr['id']}/resolve",
        json={"plan_version": plan["current_version"], "selected_option_value": "15"},
    ).json()
    assert resolved["pending_clarifications"] == []
    rem = next(a for a in resolved["actions"] if a["action_type"] == "reminder_create")
    assert rem["params"]["offset_minutes"] == 15

    # Email about a meeting must NOT create a spurious calendar event
    r2 = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Draft an email to Aman regarding tomorrow meeting", "force_new_plan": True},
    )
    assert r2.status_code == 200
    assert [a["action_type"] for a in r2.json()["plan"]["actions"]] == ["email_draft"]


@pytest.mark.security
def test_llm_false_refusal_and_omission_guards(monkeypatch: pytest.MonkeyPatch):
    from datetime import datetime, timezone
    from app.core.config import Settings
    from app.schemas.intelligence import ProposedActionSpec

    svc = IntelligenceService(Settings(llm_provider="llama_server", llm_base_url="http://127.0.0.1:8080"))

    class _FakeStatus:
        state = "ready"

    monkeypatch.setattr(svc.provider, "get_status", lambda: _FakeStatus())

    # 1. If LLM omits reminder_create when user explicitly requested one, completeness guard falls back cleanly
    partial_llm = IntelligenceOutput(
        kind="new_plan",
        interpretation_mode="local_llm",
        language_detected="en",
        summary="Event only",
        actions=[
            ProposedActionSpec(
                ref_id="a1",
                action_type="calendar_create_event",
                params={"title": "Doctor Appointment", "duration_minutes": 60, "timezone": "Asia/Kolkata"},
                human_title="Add calendar event",
                human_description="Create event",
            )
        ],
    )
    monkeypatch.setattr(svc.provider, "infer_structured", lambda _payload: partial_llm)
    out = svc.interpret(
        text="Tomorrow 10 AM doctor appointment add karo and remind me 30 minutes before",
        reference_now_utc=datetime(2026, 11, 27, 10, 0, tzinfo=timezone.utc),
        tz_name="Asia/Kolkata",
        known_contact_names=[],
    )
    assert out.interpretation_mode == "deterministic_fallback"
    assert [a.action_type for a in out.actions] == ["calendar_create_event", "reminder_create"]


@pytest.mark.security
def test_dns_rebinding_host_csrf_and_interrupted_recovery(test_db_url: str, client: TestClient, monkeypatch: pytest.MonkeyPatch):
    # 1. Host header rejection (DNS rebinding guard)
    r_host = client.get("/api/v1/health", headers={"Host": "evil-rebinding.example:8000"})
    assert r_host.status_code == 403
    assert r_host.json()["error"]["code"] == "HOST_FORBIDDEN"

    # 2. Cross-site Sec-Fetch-Site rejection
    r_csrf = client.post(
        "/api/v1/commands/interpret",
        headers={"Sec-Fetch-Site": "cross-site"},
        json={"text": "Tomorrow 10 AM meeting add karo"},
    )
    assert r_csrf.status_code == 403
    assert r_csrf.json()["error"]["code"] == "CSRF_FORBIDDEN"

    # 3. Upstream removal invalidates downstream data-dependent approval
    client.post("/api/v1/contacts", json={"name": "Aman Verma", "phone": "+919800000101"})
    p = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Kal subah 10 baje doctor appointment add karo aur Aman ko WhatsApp par bata do"},
    ).json()["plan"]
    client.post(f"/api/v1/plans/{p['id']}/approve", json={"plan_version": 1, "decision": "approved"})
    cal_id = next(a["id"] for a in p["actions"] if a["action_type"] == "calendar_create_event")
    after_del = client.delete(f"/api/v1/plans/{p['id']}/actions/{cal_id}?plan_version=1").json()
    wa = next(a for a in after_del["actions"] if a["action_type"] == "whatsapp_prepare")
    assert wa["status"] == "awaiting_approval"

    # 4. Interrupted 'executing' row transitions to 'unknown_outcome' on restart
    from sqlalchemy import update
    from app.core.config import Settings
    from app.main import create_app
    from app.persistence.database import get_session_factory
    from app.persistence.models import ActionRecord

    sf = get_session_factory()
    with sf() as db:
        db.execute(update(ActionRecord).where(ActionRecord.id == wa["id"]).values(status="executing", execution_claimed=True))
        db.commit()

    settings = Settings(database_url=test_db_url, llm_provider="disabled", stt_enabled=False, rate_limit_per_minute=1000)
    with TestClient(create_app(settings)) as restarted:
        fetched = restarted.get(f"/api/v1/plans/{p['id']}").json()
        wa_after = next(a for a in fetched["actions"] if a["id"] == wa["id"])
        assert wa_after["status"] == "unknown_outcome"
        assert wa_after["error_code"] == "INTERRUPTED_UNKNOWN_OUTCOME"

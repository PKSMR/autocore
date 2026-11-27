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
    from datetime import datetime
    from zoneinfo import ZoneInfo
    cal_act = next(a for a in resolved["actions"] if a["action_type"] == "calendar_create_event")
    local_start = datetime.fromisoformat(cal_act["params"]["start_at_utc"]).astimezone(ZoneInfo("Asia/Kolkata"))
    assert local_start.hour == 20 and local_start.minute == 0
    assert "8:00 PM IST" in cal_act["human_description"]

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

        # 5. UNKNOWN_OUTCOME actions must never be re-approved or edited blindly
        app_unknown = restarted.post(
            f"/api/v1/plans/{p['id']}/approve",
            json={"plan_version": fetched["current_version"], "action_ids": [wa["id"]], "decision": "approved"},
        )
        assert app_unknown.status_code == 422
        patch_unknown = restarted.patch(
            f"/api/v1/plans/{p['id']}/actions/{wa['id']}",
            json={"plan_version": fetched["current_version"], "params": {"message": "retry edit"}},
        )
        assert patch_unknown.status_code == 422


def test_sentinel_semantic_safety_and_conflict_clarifications(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    from datetime import datetime, timezone
    from app.core.config import Settings
    from app.schemas.intelligence import ProposedActionSpec

    client.post("/api/v1/contacts", json={"name": "Aman Verma", "phone": "+919800000101", "email": "aman@example.com"})
    client.post("/api/v1/contacts", json={"name": "Rahul Sharma", "phone": "+919800000102", "email": "rahul@example.com"})

    # 1. Implicit Hindi scheduling ("डॉक्टर के पास जाना है") creates calendar + whatsapp
    res_hi = client.post(
        "/api/v1/commands/interpret",
        json={"text": "कल सुबह नौ बजे डॉक्टर के पास जाना है, अमन को व्हाट्सएप पर बता दो", "force_new_plan": True},
    )
    assert res_hi.status_code == 200
    acts_hi = {a["action_type"] for a in res_hi.json()["plan"]["actions"]}
    assert acts_hi == {"calendar_create_event", "whatsapp_prepare"}

    # 2. Negated channel guard strips forbidden email_draft even if mocked LLM emits one
    svc = IntelligenceService(Settings(llm_provider="llama_server", enable_deterministic_fast_path=False))
    monkeypatch.setattr(svc.provider, "get_status", lambda: type("S", (), {"state": "ready"})())
    leaky_llm = IntelligenceOutput(
        kind="new_plan",
        interpretation_mode="local_llm",
        language_detected="hinglish",
        summary="Meeting, reminder, email",
        actions=[
            ProposedActionSpec(ref_id="a1", action_type="calendar_create_event", params={"title": "Meeting", "duration_minutes": 60, "timezone": "Asia/Kolkata"}, human_title="Event", human_description="Event"),
            ProposedActionSpec(ref_id="a2", action_type="reminder_create", params={"title": "Reminder", "offset_minutes": 15, "source_action_ref": "a1"}, human_title="Reminder", human_description="Rem"),
            ProposedActionSpec(ref_id="a3", action_type="email_draft", params={"recipient_query": "Rahul", "subject": "Hi", "body": "Hi"}, human_title="Email", human_description="Email"),
        ],
    )
    monkeypatch.setattr(svc.provider, "infer_structured", lambda _p: leaky_llm)
    guarded_neg = svc.interpret(
        "Kal 10 AM meeting add karo, email mat bhejna, sirf reminder 15 min pehle lagana",
        datetime(2026, 11, 27, 10, 0, tzinfo=timezone.utc),
        "Asia/Kolkata",
        ["Aman Verma", "Rahul Sharma"],
    )
    assert [a.action_type for a in guarded_neg.actions] == ["calendar_create_event", "reminder_create"]

    # 3. Casual chat must NOT turn into hallucinated task_create
    joke_out = svc.interpret(
        "Tell me a Hindi joke",
        datetime(2026, 11, 27, 10, 0, tzinfo=timezone.utc),
        "Asia/Kolkata",
        [],
    )
    assert joke_out.kind == "unsupported"

    # 4. Reported message payload ("ki kal 10 baje clinic jana hai") must NOT create calendar event
    msg_only = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Aman ko WhatsApp par message prepare karo ki kal 10 baje clinic jana hai", "force_new_plan": True},
    )
    assert msg_only.status_code == 200
    assert [a["action_type"] for a in msg_only.json()["plan"]["actions"]] == ["whatsapp_prepare"]

    # 5. Conflicting time ("10 ya 11 baje") requests clarification before allowing approval
    conflict = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Kal subah 10 ya 11 baje doctor appointment add karo", "force_new_plan": True},
    )
    assert conflict.status_code == 200
    c_body = conflict.json()
    assert c_body["outcome"] == "clarification_needed"
    assert c_body["plan"]["status"] == "needs_clarification"
    clr = c_body["plan"]["pending_clarifications"][0]
    assert len(clr["options"]) == 2
    bad_approve = client.post(f"/api/v1/plans/{c_body['plan']['id']}/approve", json={"plan_version": 1, "decision": "approved"})
    assert bad_approve.status_code == 422
    resolved = client.post(
        f"/api/v1/plans/{c_body['plan']['id']}/clarifications/{clr['id']}/resolve",
        json={"plan_version": 1, "selected_option_value": "tomorrow 11 am"},
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "awaiting_approval"

    # 6. Hedging/uncertain phrase requires explicit confirmation & supports cancelling via clarification
    hedged = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Shayad Aman ko WhatsApp par inform karna hai", "force_new_plan": True},
    )
    assert hedged.status_code == 200
    h_body = hedged.json()
    assert h_body["outcome"] == "clarification_needed"
    h_clr = h_body["plan"]["pending_clarifications"][0]
    assert h_clr["field_name"] == "intent_confirmation"
    declined = client.post(
        f"/api/v1/plans/{h_body['plan']['id']}/clarifications/{h_clr['id']}/resolve",
        json={"plan_version": 1, "selected_option_value": "cancel"},
    )
    assert declined.status_code == 200
    assert declined.json()["status"] == "cancelled"


@pytest.mark.security
def test_audio_stream_limit_reminders_due_and_model_checksum(client: TestClient):
    import sys
    from pathlib import Path

    # 1. Oversized Content-Length rejected cleanly without buffering >10MB
    big = client.post(
        "/api/v1/speech/transcribe",
        headers={"Content-Type": "audio/wav", "Content-Length": str(15 * 1024 * 1024)},
        content=b"RIFF",
    )
    assert big.status_code == 200
    assert big.json()["status"] == "transcription_failed"
    assert "exceeds 10 MB" in big.json()["message"]

    # 2. Due reminder surfacing & acknowledgment transition
    p = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Remind me at 2020-01-01 09:00 AM to take vitamins", "force_new_plan": True},
    ).json()["plan"]
    client.post(f"/api/v1/plans/{p['id']}/approve", json={"plan_version": 1, "decision": "approved"})
    client.post(f"/api/v1/plans/{p['id']}/execute", json={"plan_version": 1})
    due = client.get("/api/v1/reminders/due").json()
    assert len(due) >= 1
    ack = client.post(f"/api/v1/reminders/{due[0]['id']}/acknowledge").json()
    assert ack["status"] == "delivered"

    # 3. Checksum verifier detects single-byte corruption (runs where repo scripts/ is present)
    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    if (scripts_dir / "setup_models.py").exists():
        import hashlib
        import tempfile

        sys.path.insert(0, str(scripts_dir))
        import setup_models

        with tempfile.NamedTemporaryFile(delete=False) as tf:
            tf.write(b"autocore-test")
            p_tmp = Path(tf.name)
        try:
            good_hash = hashlib.sha256(b"autocore-test").hexdigest()
            assert setup_models.verify_file_integrity(p_tmp, 13, good_hash) is True
            assert setup_models.verify_file_integrity(p_tmp, 13, "0" * 64) is False
        finally:
            p_tmp.unlink(missing_ok=True)

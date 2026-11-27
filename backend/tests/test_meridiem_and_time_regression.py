from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.intelligence.llm_adapter import IntelligenceService
from app.planning.datetime_resolver import resolve_datetime
from app.schemas.intelligence import IntelligenceOutput, ProposedActionSpec


@pytest.mark.unit
@pytest.mark.parametrize(
    ("expr", "tz_name", "expected_h", "expected_m"),
    [
        ("tomorrow 12 am meeting", "Asia/Kolkata", 0, 0),
        ("tomorrow 12:30 am meeting", "Asia/Kolkata", 0, 30),
        ("tomorrow 12 midnight meeting", "UTC", 0, 0),
        ("tomorrow 00:30 meeting", "Europe/London", 0, 30),
        ("tomorrow 12 pm meeting", "Asia/Kolkata", 12, 0),
        ("tomorrow 12:30 pm meeting", "America/New_York", 12, 30),
        ("tomorrow 12 noon meeting", "Asia/Tokyo", 12, 0),
    ],
)
def test_midnight_and_noon_deterministic_resolution(
    expr: str, tz_name: str, expected_h: int, expected_m: int
):
    ref = datetime(2026, 11, 27, 10, 0, tzinfo=timezone.utc)
    res = resolve_datetime(expr, ref, tz_name)
    assert res.time_ambiguous is False
    assert res.hour == expected_h
    assert res.minute == expected_m
    assert res.start_at_utc is not None
    local_dt = res.start_at_utc.astimezone(ZoneInfo(tz_name))
    assert local_dt.hour == expected_h
    assert local_dt.minute == expected_m


@pytest.mark.integration
@pytest.mark.parametrize(
    ("prompt", "tz_name", "meridiem_choice", "expected_local_h", "expected_local_m", "expected_date_mode"),
    [
        ("Tomorrow 8 o'clock dentist appointment add karo", "Asia/Kolkata", "pm", 20, 0, "tomorrow"),
        ("Tomorrow 8 o'clock dentist appointment add karo", "Asia/Kolkata", "am", 8, 0, "tomorrow"),
        ("Today 7:30 doctor appointment add karo", "Asia/Kolkata", "pm", 19, 30, "today"),
        ("Today 7:30 doctor appointment add karo", "Asia/Kolkata", "am", 7, 30, "today"),
        ("2026-12-05 1:15 meeting add karo", "America/New_York", "pm", 13, 15, "2026-12-05"),
        ("2026-12-05 1:15 meeting add karo", "America/New_York", "am", 1, 15, "2026-12-05"),
        ("2026-07-15 11:45 checkup add karo", "Europe/London", "pm", 23, 45, "2026-07-15"),
        ("Tomorrow 12 o'clock appointment add karo", "Asia/Kolkata", "am", 0, 0, "tomorrow"),
        ("Tomorrow 12 o'clock appointment add karo", "Asia/Kolkata", "pm", 12, 0, "tomorrow"),
        ("2026-12-10 12:30 lunch meeting add karo", "Asia/Tokyo", "pm", 12, 30, "2026-12-10"),
        ("2026-12-10 12:30 appointment add karo", "UTC", "am", 0, 30, "2026-12-10"),
    ],
)
def test_meridiem_clarification_hours_dates_and_timezones(
    client: TestClient,
    prompt: str,
    tz_name: str,
    meridiem_choice: str,
    expected_local_h: int,
    expected_local_m: int,
    expected_date_mode: str,
):
    tz = ZoneInfo(tz_name)
    created_local_date = datetime.now(timezone.utc).astimezone(tz).date()

    r = client.post(
        "/api/v1/commands/interpret",
        json={"text": prompt, "timezone": tz_name, "force_new_plan": True},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["outcome"] == "clarification_needed"
    plan = body["plan"]
    assert len(plan["pending_clarifications"]) == 1
    clr = plan["pending_clarifications"][0]
    assert clr["field_name"] == "meridiem"

    res = client.post(
        f"/api/v1/plans/{plan['id']}/clarifications/{clr['id']}/resolve",
        json={"plan_version": plan["current_version"], "selected_option_value": meridiem_choice},
    )
    assert res.status_code == 200
    resolved_plan = res.json()
    assert resolved_plan["pending_clarifications"] == []
    assert resolved_plan["status"] == "awaiting_approval"

    cal_act = next(a for a in resolved_plan["actions"] if a["action_type"] == "calendar_create_event")
    local_dt = datetime.fromisoformat(cal_act["params"]["start_at_utc"]).astimezone(tz)
    assert local_dt.hour == expected_local_h
    assert local_dt.minute == expected_local_m
    if expected_date_mode == "today":
        assert local_dt.date() == created_local_date
    elif expected_date_mode == "tomorrow":
        assert local_dt.date() == created_local_date + timedelta(days=1)
    else:
        assert local_dt.date().isoformat() == expected_date_mode


@pytest.mark.integration
def test_meridiem_with_missing_date_prompts_date_and_preserves_resolved_time(client: TestClient):
    r = client.post(
        "/api/v1/commands/interpret",
        json={"text": "8:30 dentist appointment add karo", "timezone": "America/New_York", "force_new_plan": True},
    )
    assert r.status_code == 200
    plan = r.json()["plan"]
    clr1 = plan["pending_clarifications"][0]
    assert clr1["field_name"] == "meridiem"

    # Answering PM must NOT silently assume tomorrow; it asks for the date at 8:30 PM
    r2 = client.post(
        f"/api/v1/plans/{plan['id']}/clarifications/{clr1['id']}/resolve",
        json={"plan_version": plan["current_version"], "free_text_value": "PM"},
    )
    assert r2.status_code == 200
    p2 = r2.json()
    assert p2["status"] == "needs_clarification"
    assert len(p2["pending_clarifications"]) == 1
    clr2 = p2["pending_clarifications"][0]
    assert clr2["field_name"] == "start_at_utc"
    assert "8:30 PM" in clr2["question"]

    # Answering only a date ("2026-12-15") preserves the clarified 8:30 PM time
    r3 = client.post(
        f"/api/v1/plans/{plan['id']}/clarifications/{clr2['id']}/resolve",
        json={"plan_version": p2["current_version"], "free_text_value": "2026-12-15"},
    )
    assert r3.status_code == 200
    p3 = r3.json()
    assert p3["status"] == "awaiting_approval"
    cal = p3["actions"][0]
    local_dt = datetime.fromisoformat(cal["params"]["start_at_utc"]).astimezone(ZoneInfo("America/New_York"))
    assert local_dt.date().isoformat() == "2026-12-15"
    assert local_dt.hour == 20 and local_dt.minute == 30


@pytest.mark.integration
def test_meridiem_propagates_to_dependent_reminder_whatsapp_and_email_drafts(client: TestClient):
    client.post(
        "/api/v1/contacts",
        json={"name": "Aman Verma", "phone": "+919800000101", "email": "aman@example.com"},
    )
    r = client.post(
        "/api/v1/commands/interpret",
        json={
            "text": (
                "Tomorrow 8 o'clock doctor appointment add karo, "
                "Aman ko WhatsApp par bata do, Aman ko email bhejna, "
                "aur ek ghante pehle reminder laga dena."
            ),
            "timezone": "Asia/Kolkata",
            "force_new_plan": True,
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["outcome"] == "clarification_needed"
    plan = body["plan"]
    # Reminder already has offset_minutes=60, so only 1 clarification (meridiem) must be asked
    assert len(plan["pending_clarifications"]) == 1
    clr = plan["pending_clarifications"][0]
    assert clr["field_name"] == "meridiem"

    res = client.post(
        f"/api/v1/plans/{plan['id']}/clarifications/{clr['id']}/resolve",
        json={"plan_version": plan["current_version"], "selected_option_value": "pm"},
    )
    assert res.status_code == 200
    resolved = res.json()
    assert resolved["pending_clarifications"] == []
    assert resolved["status"] == "awaiting_approval"

    by_type = {a["action_type"]: a for a in resolved["actions"]}
    tz = ZoneInfo("Asia/Kolkata")
    cal_dt = datetime.fromisoformat(by_type["calendar_create_event"]["params"]["start_at_utc"]).astimezone(tz)
    rem_dt = datetime.fromisoformat(by_type["reminder_create"]["params"]["remind_at_utc"]).astimezone(tz)
    assert cal_dt.hour == 20 and cal_dt.minute == 0
    assert rem_dt.hour == 19 and rem_dt.minute == 0
    assert "8:00 PM IST" in by_type["whatsapp_prepare"]["params"]["message"]
    assert "8:00 PM IST" in by_type["email_draft"]["params"]["body"]

    # Approve and execute -> verify persisted outputs & truthful draft statuses
    apr = client.post(
        f"/api/v1/plans/{resolved['id']}/approve",
        json={"plan_version": resolved["current_version"], "decision": "approved"},
    )
    assert apr.status_code == 200
    exe = client.post(
        f"/api/v1/plans/{resolved['id']}/execute",
        json={"plan_version": resolved["current_version"]},
    )
    assert exe.status_code == 200
    exe_by_type = {a["action_type"]: a for a in exe.json()["actions"]}
    assert exe_by_type["calendar_create_event"]["status"] == "completed"
    assert exe_by_type["reminder_create"]["status"] == "completed"
    assert exe_by_type["whatsapp_prepare"]["status"] == "awaiting_user_action"
    assert exe_by_type["email_draft"]["status"] == "awaiting_user_action"
    assert "8%3A00%20PM" in exe_by_type["whatsapp_prepare"]["result_payload"]["whatsapp_url"]
    assert "8%3A00%20PM" in exe_by_type["email_draft"]["result_payload"]["mailto_url"]


@pytest.mark.integration
def test_standalone_reminder_meridiem_and_ui_patch_validation(client: TestClient):
    client.post(
        "/api/v1/contacts",
        json={"name": "Aman Verma", "phone": "+919800000101", "email": "aman@example.com"},
    )

    # 1. Standalone reminder with ambiguous 8 o'clock -> clarifies to 8:00 PM
    r = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Remind me at 8 o'clock tomorrow to take medicine", "timezone": "Asia/Kolkata", "force_new_plan": True},
    )
    assert r.status_code == 200
    plan = r.json()["plan"]
    clr = plan["pending_clarifications"][0]
    assert clr["field_name"] == "meridiem"
    resolved = client.post(
        f"/api/v1/plans/{plan['id']}/clarifications/{clr['id']}/resolve",
        json={"plan_version": plan["current_version"], "selected_option_value": "pm"},
    ).json()
    rem_dt = datetime.fromisoformat(resolved["actions"][0]["params"]["remind_at_utc"]).astimezone(ZoneInfo("Asia/Kolkata"))
    assert rem_dt.hour == 20 and rem_dt.minute == 0

    # 2. UI PATCH recalculates linked reminder time & rejects invalid phone/email
    r2 = client.post(
        "/api/v1/commands/interpret",
        json={
            "text": "Kal subah 10 baje doctor appointment add karo, ek ghante pehle reminder lagao, Aman ko WhatsApp karo",
            "force_new_plan": True,
        },
    ).json()["plan"]
    rem_act = next(a for a in r2["actions"] if a["action_type"] == "reminder_create")
    wa_act = next(a for a in r2["actions"] if a["action_type"] == "whatsapp_prepare")

    # Editing reminder offset_minutes with remind_at_utc=None recalculates remind_at_utc
    patched_rem = client.patch(
        f"/api/v1/plans/{r2['id']}/actions/{rem_act['id']}",
        json={"plan_version": r2["current_version"], "params": {"offset_minutes": 30, "remind_at_utc": None}},
    )
    assert patched_rem.status_code == 200
    p_rem = patched_rem.json()
    rem_updated = next(a for a in p_rem["actions"] if a["id"] == rem_act["id"])
    assert rem_updated["params"]["remind_at_utc"] is not None
    assert "9:30 AM IST" in rem_updated["human_description"]

    # Invalid phone rejected cleanly at PATCH time (422)
    bad_phone = client.patch(
        f"/api/v1/plans/{p_rem['id']}/actions/{wa_act['id']}",
        json={"plan_version": p_rem["current_version"], "params": {"phone_e164": "12345"}},
    )
    assert bad_phone.status_code == 422


@pytest.mark.unit
def test_llm_enrichment_preserves_hour_hint_for_meridiem_clarification(monkeypatch: pytest.MonkeyPatch):
    svc = IntelligenceService(Settings(llm_provider="llama_server", enable_deterministic_fast_path=False))
    monkeypatch.setattr(svc.provider, "get_status", lambda: type("S", (), {"state": "ready"})())

    def _fake_infer(payload: dict) -> IntelligenceOutput:
        from app.intelligence.llm_adapter import _enrich_dates_deterministically

        raw = IntelligenceOutput(
            kind="new_plan",
            interpretation_mode="local_llm",
            language_detected="hinglish",
            summary="Dentist appointment",
            actions=[
                ProposedActionSpec(
                    ref_id="a1",
                    action_type="calendar_create_event",
                    params={"title": "Dentist Appointment", "duration_minutes": 60, "timezone": "Asia/Kolkata"},
                    human_title="Add calendar event: Dentist Appointment",
                    human_description="Create dentist event",
                )
            ],
        )
        return _enrich_dates_deterministically(raw, payload)

    monkeypatch.setattr(svc.provider, "infer_structured", _fake_infer)
    out = svc.interpret(
        "Tomorrow 8 o'clock dentist appointment add karo",
        datetime(2026, 11, 27, 10, 0, tzinfo=timezone.utc),
        "Asia/Kolkata",
        [],
    )
    assert out.actions[0].params.get("time_ambiguous") is True
    assert out.actions[0].params.get("hour_hint") == 8
    assert out.actions[0].params.get("minute_hint") == 0

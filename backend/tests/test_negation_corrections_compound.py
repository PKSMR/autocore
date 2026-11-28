from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.intelligence.fallback_parser import parse_command_deterministic
from app.services.contacts import resolve_contact_by_query


@pytest.mark.unit
def test_negation_does_not_cancel_plan_or_trigger_false_conflict():
    ref = datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc)
    active_ctx = {
        "plan_id": "pln_1",
        "version": 1,
        "has_editable_actions": True,
        "actions": [{"id": "act_1", "action_type": "calendar_create_event", "status": "awaiting_approval", "title": "Meeting"}],
    }

    corr = parse_command_deterministic(
        "Don't cancel the meeting, just change the time to 6 PM",
        ref,
        "Asia/Kolkata",
        [],
        active_plan_summary=active_ctx,
    )
    assert corr.kind == "correction"
    assert len(corr.corrections) == 1
    assert corr.corrections[0].operation == "update_time"
    assert corr.corrections[0].new_hour == 18
    assert corr.corrections[0].new_meridiem == "pm"

    no_msg = parse_command_deterministic(
        "Do not message Aman, just add a reminder tomorrow at 5 PM to take medicine",
        ref,
        "Asia/Kolkata",
        ["Aman Verma"],
    )
    assert no_msg.kind == "new_plan"
    types = [a.action_type for a in no_msg.actions]
    assert types == ["reminder_create"]
    assert "uncertainty_prompt" not in no_msg.actions[0].params


@pytest.mark.unit
def test_task_bana_do_and_clean_task_titles():
    ref = datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc)

    t1 = parse_command_deterministic("Add a task to buy groceries", ref, "Asia/Kolkata", [])
    assert t1.kind == "new_plan"
    assert [a.action_type for a in t1.actions] == ["task_create"]
    assert t1.actions[0].params["title"] == "Buy Groceries"

    t2 = parse_command_deterministic("Medicines order karne ka task bana do", ref, "Asia/Kolkata", [])
    assert t2.kind == "new_plan"
    assert [a.action_type for a in t2.actions] == ["task_create"]
    assert "Medicines Order" in t2.actions[0].params["title"]


@pytest.mark.unit
def test_negative_override_with_replacement_recipient_and_title_extraction():
    ref = datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc)
    res = parse_command_deterministic(
        "Do not message Aman, message Rahul at tomorrow 10 AM meeting",
        ref,
        "Asia/Kolkata",
        ["Aman Verma", "Rahul Sharma"],
    )
    wa = next(a for a in res.actions if a.action_type == "whatsapp_prepare")
    assert wa.params["recipient_query"] == "Rahul"

    dr = parse_command_deterministic(
        "Send WhatsApp to Dr. Meera about tomorrow 10 AM appointment",
        ref,
        "Asia/Kolkata",
        ["Dr. Meera Nair"],
    )
    wa_dr = next(a for a in dr.actions if a.action_type == "whatsapp_prepare")
    assert "Meera" in wa_dr.params["recipient_query"]


@pytest.mark.integration
def test_persisted_devanagari_contacts_pronoun_followup_and_negated_correction(client: TestClient):
    client.post("/api/v1/contacts/seed-demo")

    # Devanagari recipient "अमन" resolves to "Aman Verma (Demo)"
    r_deva = client.post(
        "/api/v1/commands/interpret",
        json={"text": "कल सुबह 10 बजे डॉक्टर मीटिंग ऐड करो और अमन को व्हाट्सएप करो", "force_new_plan": True},
    )
    assert r_deva.status_code == 200
    p1 = r_deva.json()["plan"]
    assert p1["status"] == "awaiting_approval"
    wa_act = next(a for a in p1["actions"] if a["action_type"] == "whatsapp_prepare")
    assert wa_act["params"]["recipient_name"] == "Aman Verma (Demo)"

    # Negated cancel correction updates time instead of cancelling, and invalidates nothing accidentally
    r_corr = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Don't cancel the meeting, just change the time to 6 PM", "session_id": p1["session_id"]},
    )
    assert r_corr.status_code == 200
    assert r_corr.json()["outcome"] == "plan_updated"
    p2 = r_corr.json()["plan"]
    assert p2["status"] == "awaiting_approval"
    cal_act = next(a for a in p2["actions"] if a["action_type"] == "calendar_create_event")
    cal_local = datetime.fromisoformat(cal_act["params"]["start_at_utc"]).astimezone(ZoneInfo("Asia/Kolkata"))
    assert cal_local.hour == 18 and cal_local.minute == 0
    wa_updated = next(a for a in p2["actions"] if a["action_type"] == "whatsapp_prepare")
    assert "6:00 PM IST" in wa_updated["params"]["message"]

    # Honorific title resolution "डॉ. मीरा" -> "Dr. Meera Nair (Demo)"
    r_dr = client.post(
        "/api/v1/commands/interpret",
        json={"text": "डॉ. मीरा को ईमेल ड्राफ्ट करो कल सुबह 9 बजे चेकअप के लिए", "force_new_plan": True},
    )
    assert r_dr.status_code == 200
    p_dr = r_dr.json()["plan"]
    email_act = next(a for a in p_dr["actions"] if a["action_type"] == "email_draft")
    assert email_act["params"]["recipient_name"] == "Dr. Meera Nair (Demo)"
    assert email_act["params"]["recipient_email"] == "meera.nair.demo@example.com"

    # Multi-turn pronoun reference "usko email..." picks up active session's recipient
    r_pro = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Aman Verma को व्हाट्सएप करो कि कल आऊंगा", "force_new_plan": True},
    )
    p_pro = r_pro.json()["plan"]
    assert p_pro["status"] == "awaiting_approval"
    r_pro_follow = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Email usko tomorrow at 10 AM regarding receipt", "session_id": p_pro["session_id"]},
    )
    assert r_pro_follow.status_code == 200
    p_pro2 = r_pro_follow.json()["plan"]
    em_pro = next(a for a in p_pro2["actions"] if a["action_type"] == "email_draft")
    assert em_pro["params"]["recipient_name"] == "Aman Verma (Demo)"

    # Same-turn pronoun resolution ("Kal Dr. Meera ke saath meeting ... aur unko WhatsApp karo")
    r_same_pro = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Kal subah 10 baje Dr. Meera ke saath appointment add karo aur unko WhatsApp par bata do", "force_new_plan": True},
    )
    assert r_same_pro.status_code == 200
    wa_same = next(a for a in r_same_pro.json()["plan"]["actions"] if a["action_type"] == "whatsapp_prepare")
    assert wa_same["params"]["recipient_name"] == "Dr. Meera Nair (Demo)"

    # English recipient replacement + Do not message Aman compound safety
    r_neg = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Do not message Aman, just add a reminder tomorrow at 5 PM to take medicine", "force_new_plan": True},
    )
    assert r_neg.status_code == 200
    p_neg = r_neg.json()["plan"]
    assert [a["action_type"] for a in p_neg["actions"]] == ["reminder_create"]
    assert p_neg["pending_clarifications"] == []

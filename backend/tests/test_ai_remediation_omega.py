from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.intelligence.fallback_parser import (
    extract_negative_constraints_detailed,
    parse_command_deterministic,
)
from app.intelligence.llm_adapter import (
    IntelligenceService,
    LlamaServerProvider,
    _apply_post_llm_safety_guards,
    _compile_wire_output,
)
from app.planning.datetime_resolver import normalize_relative_date_expr, resolve_datetime
from app.schemas.intelligence import IntelligenceOutput, ProposedActionSpec


@pytest.mark.unit
def test_bh2_032_generalized_negation_and_quoted_payloads():
    ref = datetime(2026, 11, 28, 4, 30, tzinfo=timezone.utc)

    # 1. BH2-032: "without setting any reminder or exporting an ICS file"
    out = parse_command_deterministic(
        "Add a 5:00 PM gym session today to my calendar, without setting any reminder or exporting an ICS file.",
        ref,
        "Asia/Kolkata",
        [],
    )
    assert out.kind == "new_plan"
    assert [a.action_type for a in out.actions] == ["calendar_create_event"]

    # 2. Other generalized exclusions ("mat lagana", "mat karna", "do not create", "but not", "do not send Aman a message")
    for cmd, expected_types in [
        ("Kal 10 AM meeting add karo, reminder mat lagana", ["calendar_create_event"]),
        ("Kal 10 AM meeting add karo, ics export mat karna", ["calendar_create_event"]),
        ("Tomorrow 9 AM dentist appointment add karo, do not create a reminder", ["calendar_create_event"]),
        ("Create the event tomorrow at 4 PM but not the reminder", ["calendar_create_event"]),
        ("Schedule team call tomorrow 3 PM, do not send Aman a message", ["calendar_create_event"]),
    ]:
        res = parse_command_deterministic(cmd, ref, "Asia/Kolkata", ["Aman Verma"])
        assert [a.action_type for a in res.actions] == expected_types, cmd

    # 3. "do not cancel the appointment" must NOT cancel plan or block calendar_create_event
    nc_cancel = extract_negative_constraints_detailed("Do not cancel the appointment, change it to 6 PM")
    assert "calendar_create_event" not in nc_cancel.blocked_actions

    # 4. Negation inside quoted message payload must NOT trigger cancellation or exclusion
    quoted_out = parse_command_deterministic('Message Aman "do not cancel"', ref, "Asia/Kolkata", ["Aman Verma"])
    assert quoted_out.kind == "new_plan"
    assert [a.action_type for a in quoted_out.actions] == ["whatsapp_prepare"]
    assert quoted_out.actions[0].params["recipient_query"] == "Aman"
    assert "do not cancel" in quoted_out.actions[0].params["message"].lower()

    quoted_rem = parse_command_deterministic(
        "WhatsApp Aman 'without setting any reminder'", ref, "Asia/Kolkata", ["Aman Verma"]
    )
    assert [a.action_type for a in quoted_rem.actions] == ["whatsapp_prepare"]

    # 5. Negation overridden by explicit subsequent correction in same text
    ovr_out = parse_command_deterministic(
        "Tomorrow 10 AM meeting add karo without setting any reminder, actually set a reminder 15 min before",
        ref,
        "Asia/Kolkata",
        [],
    )
    assert [a.action_type for a in ovr_out.actions] == ["calendar_create_event", "reminder_create"]
    assert ovr_out.actions[1].params["offset_minutes"] == 15

    # 6. Post-LLM safety guard strips negated actions even if LLM hallucinates them
    leaky_llm = IntelligenceOutput(
        kind="new_plan",
        interpretation_mode="local_llm",
        language_detected="en",
        summary="Gym, reminder, ICS",
        actions=[
            ProposedActionSpec(
                ref_id="a1",
                action_type="calendar_create_event",
                params={"title": "Gym Session", "duration_minutes": 60, "timezone": "Asia/Kolkata"},
                human_title="Gym",
                human_description="Gym",
            ),
            ProposedActionSpec(
                ref_id="a2",
                action_type="reminder_create",
                params={"title": "Reminder", "offset_minutes": 15, "source_action_ref": "a1"},
                depends_on_refs=["a1"],
                data_dependency_refs=["a1"],
                human_title="Rem",
                human_description="Rem",
            ),
            ProposedActionSpec(
                ref_id="a3",
                action_type="calendar_export_ics",
                params={"source_action_ref": "a1", "title": "Gym Session"},
                depends_on_refs=["a1"],
                data_dependency_refs=["a1"],
                human_title="ICS",
                human_description="ICS",
            ),
        ],
    )
    det_check = parse_command_deterministic(
        "Add a 5:00 PM gym session today to my calendar, without setting any reminder or exporting an ICS file.",
        ref,
        "Asia/Kolkata",
        [],
    )
    guarded = _apply_post_llm_safety_guards(
        "Add a 5:00 PM gym session today to my calendar, without setting any reminder or exporting an ICS file.",
        leaky_llm,
        det_check,
    )
    assert [a.action_type for a in guarded.actions] == ["calendar_create_event"]


@pytest.mark.unit
def test_bh2_034_relative_date_normalization_timezones_dst_leap_and_invalid():
    assert normalize_relative_date_expr("day_after_tomorrow") == "day after tomorrow"
    assert normalize_relative_date_expr("day-after-tomorrow") == "day after tomorrow"
    assert normalize_relative_date_expr("next_monday") == "next monday"
    assert normalize_relative_date_expr("this_friday") == "this friday"
    assert normalize_relative_date_expr("2026-11-28") == "2026-11-28"

    # Fixed clock across Asia/Kolkata, UTC, America/New_York
    # 2026-11-28 20:00 UTC == 2026-11-29 01:30 IST == 2026-11-28 15:00 EST
    ref_utc = datetime(2026, 11, 28, 20, 0, tzinfo=timezone.utc)
    res_ist = resolve_datetime("day_after_tomorrow 10 am", ref_utc, "Asia/Kolkata")
    res_utc = resolve_datetime("day-after-tomorrow 10 am", ref_utc, "UTC")
    res_nyc = resolve_datetime("day_after_tomorrow 10 am", ref_utc, "America/New_York")
    assert res_ist.date_resolved.isoformat() == "2026-12-01"
    assert res_utc.date_resolved.isoformat() == "2026-11-30"
    assert res_nyc.date_resolved.isoformat() == "2026-11-30"

    # Variants aaj, kal, parso, parson, next_monday, this_friday
    ref_wed = datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc)
    assert resolve_datetime("aaj 5 pm", ref_wed, "UTC").date_resolved.isoformat() == "2026-11-25"
    assert resolve_datetime("kal 5 pm", ref_wed, "UTC").date_resolved.isoformat() == "2026-11-26"
    assert resolve_datetime("parso 5 pm", ref_wed, "UTC").date_resolved.isoformat() == "2026-11-27"
    assert resolve_datetime("parson 5 pm", ref_wed, "UTC").date_resolved.isoformat() == "2026-11-27"
    assert resolve_datetime("next_monday 10 am", ref_wed, "UTC").date_resolved.isoformat() == "2026-12-07"
    assert resolve_datetime("this_friday 10 am", ref_wed, "UTC").date_resolved.isoformat() == "2026-11-27"

    # DST gap & fold in America/New_York + leap year + Feb 30 invalid
    gap = resolve_datetime("2026-03-08 2:30 am", ref_wed, "America/New_York")
    assert gap.dst_nonexistent is True and gap.start_at_utc is None
    fold = resolve_datetime("2026-11-01 1:30 am", ref_wed, "America/New_York")
    assert fold.dst_ambiguous is True and len(fold.dst_options) == 2
    assert resolve_datetime("2028-02-29 9 am", ref_wed, "UTC").date_resolved.isoformat() == "2028-02-29"
    inv = resolve_datetime("2026-02-30 9 am", ref_wed, "UTC")
    assert inv.date_invalid is True

    # Correction parsing & wire compilation for day after tomorrow / day_after_tomorrow
    active_ctx = {
        "plan_id": "pln_1",
        "version": 1,
        "has_editable_actions": True,
        "actions": [{"id": "act_1", "action_type": "calendar_create_event", "status": "awaiting_approval", "title": "Dentist"}],
    }
    corr = parse_command_deterministic(
        "Shift it to day after tomorrow instead of tomorrow.",
        ref_wed,
        "Asia/Kolkata",
        [],
        active_plan_summary=active_ctx,
    )
    assert corr.kind == "correction"
    assert corr.corrections[0].operation == "update_date"
    assert corr.corrections[0].new_date_expr == "day after tomorrow"

    compiled = _compile_wire_output(
        {
            "kind": "correction",
            "lang": "en",
            "summary": "Shift date",
            "corrections": [{"op": "update_date", "target": "calendar", "date_expr": "day_after_tomorrow"}],
            "actions": [],
            "unsupported_reason": None,
        },
        {"timezone": "Asia/Kolkata"},
    )
    assert compiled.corrections[0].new_date_expr == "day after tomorrow"


@pytest.mark.unit
def test_bh2_036_recipient_replacement_vs_add_remove_content_channel():
    ref = datetime(2026, 11, 28, 4, 30, tzinfo=timezone.utc)
    active_ctx = {
        "plan_id": "pln_1",
        "version": 1,
        "has_editable_actions": True,
        "actions": [
            {"id": "a1", "action_type": "calendar_create_event", "status": "awaiting_approval", "title": "Design Handover"},
            {"id": "a2", "action_type": "whatsapp_prepare", "status": "awaiting_approval", "title": "WhatsApp", "recipient": "Aman"},
        ],
    }

    # 1. Replace recipient English & Hinglish
    r1 = parse_command_deterministic(
        "Send the WhatsApp message to Siddharth instead of Aman.",
        ref,
        "Asia/Kolkata",
        ["Aman Verma"],
        active_plan_summary=active_ctx,
    )
    assert r1.kind == "correction"
    assert [c.operation for c in r1.corrections] == ["replace_recipient"]
    assert r1.corrections[0].new_recipient_query == "Siddharth"
    assert r1.corrections[0].exclude_recipient_query == "Aman"

    r2 = parse_command_deterministic(
        "Aman ki jagah Rahul",
        ref,
        "Asia/Kolkata",
        ["Aman Verma", "Rahul Sharma"],
        active_plan_summary=active_ctx,
    )
    assert r2.kind == "correction"
    assert [c.operation for c in r2.corrections] == ["replace_recipient"]
    assert r2.corrections[0].new_recipient_query == "Rahul"

    # 2. Add recipient -> add_action, NOT replace_recipient
    r_add = parse_command_deterministic(
        "Also message Priya on WhatsApp",
        ref,
        "Asia/Kolkata",
        ["Aman Verma", "Priya Nair"],
        active_plan_summary=active_ctx,
    )
    assert r_add.kind == "correction"
    assert [c.operation for c in r_add.corrections] == ["add_action"]
    assert r_add.corrections[0].new_action is not None
    assert r_add.corrections[0].new_action.params["recipient_query"] == "Priya"

    # 3. Remove recipient -> remove_action, NOT replace_recipient
    r_rem = parse_command_deterministic(
        "Aman ko mat bhejna",
        ref,
        "Asia/Kolkata",
        ["Aman Verma"],
        active_plan_summary=active_ctx,
    )
    assert r_rem.kind == "correction"
    assert [c.operation for c in r_rem.corrections] == ["remove_action"]
    assert r_rem.corrections[0].exclude_recipient_query == "Aman"

    # 4. Change channel ("email instead of WhatsApp") -> remove whatsapp + add email
    r_chan = parse_command_deterministic(
        "Send it by email instead of WhatsApp",
        ref,
        "Asia/Kolkata",
        ["Aman Verma"],
        active_plan_summary=active_ctx,
    )
    assert r_chan.kind == "correction"
    assert [c.operation for c in r_chan.corrections] == ["remove_action", "add_action"]
    assert r_chan.corrections[1].new_action is not None
    assert r_chan.corrections[1].new_action.action_type == "email_draft"

    # 5. Message content edit must NOT trigger replace_recipient
    r_content = parse_command_deterministic(
        "Change the WhatsApp message to I am running late",
        ref,
        "Asia/Kolkata",
        ["Aman Verma"],
        active_plan_summary=active_ctx,
    )
    assert not (r_content.kind == "correction" and any(c.operation == "replace_recipient" for c in r_content.corrections))


@pytest.mark.unit
def test_benchmark_repairs_and_post_llm_guards():
    ref = datetime(2026, 11, 28, 4, 30, tzinfo=timezone.utc)

    # BH2-008
    b8 = parse_command_deterministic(
        "Kindly do the needful and block half an hour at 4 PM today for the vendor call, also ping Ritu on WhatsApp about it.",
        ref,
        "Asia/Kolkata",
        [],
    )
    assert b8.kind == "new_plan"
    assert [a.action_type for a in b8.actions] == ["calendar_create_event", "whatsapp_prepare"]
    assert b8.actions[0].params["duration_minutes"] == 30
    assert b8.actions[1].params["recipient_query"] == "Ritu"
    assert b8.actions[1].data_dependency_refs == ["act_cal"]

    # BH2-023
    b23 = parse_command_deterministic(
        "Block next Monday at 10:30 AM for the quarterly roadmap review.",
        ref,
        "Asia/Kolkata",
        [],
    )
    assert b23.kind == "new_plan"
    assert [a.action_type for a in b23.actions] == ["calendar_create_event"]

    # BH2-039
    active_hi = {
        "plan_id": "pln_hi",
        "version": 1,
        "has_editable_actions": True,
        "actions": [{"id": "a1", "action_type": "calendar_create_event", "status": "awaiting_approval", "title": "टीम मीटिंग"}],
    }
    b39 = parse_command_deterministic("सुबह 9 बजे की जगह दोपहर 1 बजे कर दो।", ref, "Asia/Kolkata", [], active_plan_summary=active_hi)
    assert b39.kind == "correction"
    assert b39.corrections[0].operation == "update_time"
    assert b39.corrections[0].new_hour == 13
    assert b39.corrections[0].new_meridiem == "pm"

    # conf_08: two overlapping meetings
    c08 = parse_command_deterministic(
        "Schedule two overlapping meetings tomorrow at 3 PM: dental visit and bank call",
        ref,
        "Asia/Kolkata",
        [],
    )
    assert c08.kind == "new_plan"
    assert [a.action_type for a in c08.actions] == ["calendar_create_event", "calendar_create_event"]
    assert c08.actions[0].params["title"] == "Dental Visit"
    assert c08.actions[1].params["title"] == "Bank Call"

    # ns_12: dedupe repeated email_draft from LLM for "Email to uhh"
    det_ns12 = parse_command_deterministic("Email to uhh", ref, "Asia/Kolkata", [])
    assert [a.action_type for a in det_ns12.actions] == ["email_draft"]
    assert det_ns12.actions[0].params["recipient_query"] == "unknown"
    spam_llm = IntelligenceOutput(
        kind="new_plan",
        interpretation_mode="local_llm",
        language_detected="en",
        summary="Emails",
        actions=[
            ProposedActionSpec(ref_id=f"a{i}", action_type="email_draft", params={"recipient_query": q, "subject": "Hi", "body": "Hi"}, human_title="Email", human_description="Email")
            for i, q in enumerate(["uhh", "unknown", "Uhh 2", "recipient"], start=1)
        ],
    )
    guarded_ns12 = _apply_post_llm_safety_guards("Email to uhh", spam_llm, det_ns12)
    assert [a.action_type for a in guarded_ns12.actions] == ["email_draft"]

    # en_07: no spurious task_create alongside task_complete
    det_en07 = parse_command_deterministic("Finish the task order blood glucose test strips", ref, "Asia/Kolkata", [])
    assert [a.action_type for a in det_en07.actions] == ["task_complete"]
    leaky_en07 = IntelligenceOutput(
        kind="new_plan",
        interpretation_mode="local_llm",
        language_detected="en",
        summary="Tasks",
        actions=[
            ProposedActionSpec(ref_id="a1", action_type="task_complete", params={"task_title_query": "order blood glucose test strips"}, human_title="Done", human_description="Done"),
            ProposedActionSpec(ref_id="a2", action_type="task_create", params={"title": "Order Blood Glucose Test Strips"}, human_title="Create", human_description="Create"),
        ],
    )
    guarded_en07 = _apply_post_llm_safety_guards("Finish the task order blood glucose test strips", leaky_en07, det_en07)
    assert [a.action_type for a in guarded_en07.actions] == ["task_complete"]

    # BH-051 wire compilation for add_action
    wire_add = _compile_wire_output(
        {
            "kind": "correction",
            "lang": "en",
            "summary": "Add ICS export",
            "corrections": [
                {
                    "op": "add_action",
                    "target": "calendar",
                    "new_action": {"id": "a_new", "type": "calendar_export_ics", "title": None, "source_ref": None},
                }
            ],
            "actions": [],
            "unsupported_reason": None,
        },
        {"timezone": "Asia/Kolkata"},
    )
    assert wire_add.kind == "correction"
    assert wire_add.corrections[0].operation == "add_action"
    assert wire_add.corrections[0].new_action is not None
    assert wire_add.corrections[0].new_action.action_type == "calendar_export_ics"


@pytest.mark.unit
def test_llama_server_provider_close():
    svc = IntelligenceService(Settings(llm_provider="llama_server", llm_base_url="http://127.0.0.1:8080"))
    assert isinstance(svc.provider, LlamaServerProvider)
    assert svc.provider._client.is_closed is False
    svc.close()
    assert svc.provider._client.is_closed is True


@pytest.mark.integration
def test_bh051_add_action_dependency_propagation_approval_invalidation_and_completed_rejection(client: TestClient):
    client.post("/api/v1/contacts", json={"name": "Aman Verma", "phone": "+919800000101", "email": "aman@example.com"})
    client.post("/api/v1/contacts", json={"name": "Rahul Sharma", "phone": "+919800000102", "email": "rahul@example.com"})

    # 1. Create active plan and approve v1
    p1_res = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Create a calendar event for the community blood donation camp on Sunday from 9 AM to 1 PM."},
    )
    assert p1_res.status_code == 200
    p1 = p1_res.json()["plan"]
    sid = p1["session_id"]
    cal_id = p1["actions"][0]["id"]
    assert p1["actions"][0]["params"]["duration_minutes"] == 240

    app_v1 = client.post(f"/api/v1/plans/{p1['id']}/approve", json={"plan_version": 1, "decision": "approved"})
    assert app_v1.status_code == 200
    assert app_v1.json()["status"] == "ready"

    # 2. BH-051: "Also export an ICS file for it." adds linked calendar_export_ics, bumps version, invalidates v1 approval!
    p2_res = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Also export an ICS file for it.", "session_id": sid},
    )
    assert p2_res.status_code == 200
    assert p2_res.json()["outcome"] == "plan_updated"
    p2 = p2_res.json()["plan"]
    assert p2["current_version"] == 2
    assert p2["status"] == "awaiting_approval"
    assert [a["action_type"] for a in p2["actions"]] == ["calendar_create_event", "calendar_export_ics"]
    ics_act = p2["actions"][1]
    assert ics_act["params"]["source_action_ref"] == cal_id
    assert ics_act["depends_on"] == [cal_id]
    assert ics_act["data_dependencies"] == [cal_id]

    # Stale v1 approval fails with 409
    stale_exec = client.post(f"/api/v1/plans/{p1['id']}/execute", json={"plan_version": 1})
    assert stale_exec.status_code == 409

    # 3. Add preparation task via Hinglish ("Isme ek preparation task bhi add kar do.")
    p3_res = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Isme ek preparation task bhi add kar do.", "session_id": sid},
    )
    assert p3_res.status_code == 200
    p3 = p3_res.json()["plan"]
    assert p3["current_version"] == 3
    assert [a["action_type"] for a in p3["actions"]] == ["calendar_create_event", "calendar_export_ics", "task_create"]

    # 4. Approve and execute v3, then verify add_action rejects cleanly on completed plan
    client.post(f"/api/v1/plans/{p1['id']}/approve", json={"plan_version": 3, "decision": "approved"})
    exe = client.post(f"/api/v1/plans/{p1['id']}/execute", json={"plan_version": 3})
    assert exe.status_code == 200
    assert exe.json()["status"] in {"completed", "awaiting_user_action"}

    # Once all actions in plan are terminal, add_action rejects cleanly without mutating executed plan
    completed_only = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Tomorrow 10 AM dentist appointment add karo", "force_new_plan": True},
    ).json()["plan"]
    client.post(f"/api/v1/plans/{completed_only['id']}/approve", json={"plan_version": 1, "decision": "approved"})
    client.post(f"/api/v1/plans/{completed_only['id']}/execute", json={"plan_version": 1})
    reject_add = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Also export an ICS file for it.", "session_id": completed_only["session_id"]},
    )
    assert reject_add.status_code in {403, 422}
    fetched_completed = client.get(f"/api/v1/plans/{completed_only['id']}").json()
    assert len(fetched_completed["actions"]) == 1

    # Direct engine call on completed plan raises ValidationDomainError
    from app.core.errors import ValidationDomainError
    from app.persistence.database import get_session_factory
    from app.persistence.models import Plan
    from app.planning.engine import apply_corrections_to_plan
    from app.schemas.intelligence import ProposedCorrection

    sf = get_session_factory()
    with sf() as db:
        db_plan = db.get(Plan, completed_only["id"])
        assert db_plan is not None
        with pytest.raises(ValidationDomainError):
            apply_corrections_to_plan(
                db=db,
                plan=db_plan,
                source_text="Also export an ICS file for it.",
                intel=IntelligenceOutput(
                    kind="correction",
                    interpretation_mode="deterministic_fallback",
                    language_detected="en",
                    summary="Add ICS",
                    corrections=[
                        ProposedCorrection(
                            operation="add_action",
                            target_hint="calendar",
                            new_action=ProposedActionSpec(
                                ref_id="add_ics",
                                action_type="calendar_export_ics",
                                params={"title": "Dentist Appointment"},
                                human_title="Export ICS",
                                human_description="Export ICS",
                            ),
                        )
                    ],
                ),
                reference_now_utc=datetime(2026, 11, 28, 4, 30, tzinfo=timezone.utc),
            )


@pytest.mark.integration
def test_contextual_hinglish_references_revert_keep_only_and_validation_422(client: TestClient):
    client.post("/api/v1/contacts", json={"name": "Dr. Meera Nair", "phone": "+919800000103", "email": "meera@example.com"})
    client.post("/api/v1/contacts", json={"name": "Aman Verma", "phone": "+919800000101", "email": "aman@example.com"})
    client.post("/api/v1/contacts", json={"name": "Rahul Sharma", "phone": "+919800000102", "email": "rahul@example.com"})

    # 1. Start plan with Dr. Meera -> "Usko bhi bata dena" adds WhatsApp to Dr. Meera
    r1 = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Kal subah 10 baje Dr. Meera ke saath appointment add karo", "force_new_plan": True},
    )
    assert r1.status_code == 200
    p1 = r1.json()["plan"]
    sid = p1["session_id"]

    r_usko = client.post("/api/v1/commands/interpret", json={"text": "Usko bhi bata dena", "session_id": sid})
    assert r_usko.status_code == 200
    p2 = r_usko.json()["plan"]
    assert [a["action_type"] for a in p2["actions"]] == ["calendar_create_event", "whatsapp_prepare"]
    assert p2["actions"][1]["params"]["recipient_name"] == "Dr. Meera Nair"

    # 2. "Reminder ko aadha ghanta pehle kar do" adds/sets 30-min reminder
    r_rem = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Reminder ko aadha ghanta pehle kar do", "session_id": sid},
    )
    assert r_rem.status_code == 200
    p3 = r_rem.json()["plan"]
    rem_act = next(a for a in p3["actions"] if a["action_type"] == "reminder_create")
    assert rem_act["params"]["offset_minutes"] == 30

    # 3. Shift time to 5 PM, then "Pehle wala time wapas kar do" reverts back to 10 AM and propagates to WhatsApp + Reminder!
    r_shift = client.post("/api/v1/commands/interpret", json={"text": "10 nahi, 5 PM kar do", "session_id": sid})
    assert r_shift.status_code == 200
    cal_5pm = next(a for a in r_shift.json()["plan"]["actions"] if a["action_type"] == "calendar_create_event")
    assert datetime.fromisoformat(cal_5pm["params"]["start_at_utc"]).astimezone(ZoneInfo("Asia/Kolkata")).hour == 17

    r_revert = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Pehle wala time wapas kar do", "session_id": sid},
    )
    assert r_revert.status_code == 200
    p_rev = r_revert.json()["plan"]
    cal_rev = next(a for a in p_rev["actions"] if a["action_type"] == "calendar_create_event")
    assert datetime.fromisoformat(cal_rev["params"]["start_at_utc"]).astimezone(ZoneInfo("Asia/Kolkata")).hour == 10
    wa_rev = next(a for a in p_rev["actions"] if a["action_type"] == "whatsapp_prepare")
    assert "10:00 AM IST" in wa_rev["params"]["message"]

    # 4. "Same time tomorrow" and "Wahi doctor appointment parso kar do"
    r_same = client.post("/api/v1/commands/interpret", json={"text": "Same time tomorrow", "session_id": sid})
    assert r_same.status_code == 200
    assert r_same.json()["outcome"] == "plan_updated"

    r_wahi = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Wahi doctor appointment parso kar do", "session_id": sid},
    )
    assert r_wahi.status_code == 200
    assert r_wahi.json()["outcome"] == "plan_updated"

    # 5. "Bas calendar event rehne do" removes reminder & WhatsApp while preserving calendar event!
    r_keep = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Bas calendar event rehne do", "session_id": sid},
    )
    assert r_keep.status_code == 200
    p_keep = r_keep.json()["plan"]
    assert p_keep["status"] == "awaiting_approval"
    active_kept = [a["action_type"] for a in p_keep["actions"] if a["status"] != "cancelled"]
    assert active_kept == ["calendar_create_event"]

    # 6. Invalid date like 2026-02-30 in update_date correction returns 422 cleanly
    r_bad_date = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Change the date to 2026-02-30", "session_id": sid},
    )
    assert r_bad_date.status_code == 422

    # 7. Hinglish recipient replacement "Aman ki jagah Rahul" updates draft end-to-end
    p_rec = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Kal subah 11 baje meeting add karo aur Aman ko WhatsApp par bata do", "force_new_plan": True},
    ).json()["plan"]
    r_jagah = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Aman ki jagah Rahul", "session_id": p_rec["session_id"]},
    )
    assert r_jagah.status_code == 200
    wa_rahul = next(a for a in r_jagah.json()["plan"]["actions"] if a["action_type"] == "whatsapp_prepare")
    assert wa_rahul["params"]["recipient_name"] == "Rahul Sharma"
    assert "Rahul" in wa_rahul["params"]["message"]

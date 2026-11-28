from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from app.core.config import Settings
from app.intelligence.fallback_parser import parse_command_deterministic
from app.intelligence.llm_adapter import (
    IntelligenceService,
    _apply_post_llm_safety_guards,
)
from app.schemas.intelligence import IntelligenceOutput, ProposedActionSpec
from fastapi.testclient import TestClient

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import eval_human_speech as ehs  # noqa: E402


@pytest.mark.unit
@pytest.mark.parametrize(
    "utterance",
    [
        "2 nahi 3 baje kar dena.",
        "2 nahi, 3 baje.",
        "Do ki jagah teen baje.",
        "Actually make it three.",
        "तीन बजे कर देना, दो बजे नहीं।",
        "दो बजे नहीं, तीन बजे कर देना।",
        "Not two, three.",
        "Time teen baje kar do.",
    ],
)
def test_qa_sample_02_and_generalized_time_correction_variants(utterance: str):
    ref = datetime(2026, 11, 28, 4, 30, tzinfo=timezone.utc)
    active_ctx = {
        "plan_id": "pln_eye",
        "version": 1,
        "has_editable_actions": True,
        "actions": [
            {
                "id": "a1",
                "action_type": "calendar_create_event",
                "status": "awaiting_approval",
                "title": "Add calendar event: Eye Checkup",
                "start_at_utc": "2026-11-29T08:30:00+00:00",
            },
            {
                "id": "a2",
                "action_type": "whatsapp_prepare",
                "status": "awaiting_approval",
                "title": "Prepare WhatsApp message for Rahul Sharma",
                "recipient": "Rahul Sharma",
            },
        ],
    }

    out = parse_command_deterministic(
        utterance,
        ref,
        "Asia/Kolkata",
        ["Aman Verma", "Rahul Sharma"],
        active_plan_summary=active_ctx,
    )
    assert out.kind == "correction", utterance
    assert [c.operation for c in out.corrections] == ["update_time"], utterance
    assert out.corrections[0].new_hour == 3
    assert out.corrections[0].new_minute == 0

    # Without an active plan, none of these bare corrections silently create a plan or correction
    no_ctx = parse_command_deterministic(utterance, ref, "Asia/Kolkata", ["Aman Verma", "Rahul Sharma"], active_plan_summary=None)
    assert no_ctx.kind != "correction"


@pytest.mark.unit
def test_am_pm_ambiguity_and_executed_plan_safety_preserved():
    ref = datetime(2026, 11, 28, 4, 30, tzinfo=timezone.utc)

    # 1. New plan with no AM/PM cue keeps time_ambiguous=True
    amb = parse_command_deterministic("Kal 3 baje eye checkup schedule karo", ref, "Asia/Kolkata", [])
    assert amb.kind == "new_plan"
    assert amb.actions[0].params.get("time_ambiguous") is True

    # 2. Executed plan (has_editable_actions=False) never parses as correction
    executed_ctx = {
        "plan_id": "pln_done",
        "version": 1,
        "has_editable_actions": False,
        "actions": [{"id": "a1", "action_type": "calendar_create_event", "status": "completed", "title": "Eye Checkup"}],
    }
    exec_out = parse_command_deterministic("2 nahi 3 baje kar dena.", ref, "Asia/Kolkata", [], active_plan_summary=executed_ctx)
    assert exec_out.kind == "unsupported"


@pytest.mark.integration
def test_qa_sample_01_02_03_04_end_to_end_with_persisted_side_effects(client: TestClient):
    for cp in (
        {"name": "Aman Verma", "phone": "+919800000101", "email": "aman.verma@example.com"},
        {"name": "Rahul Sharma", "phone": "+919800000102", "email": "rahul.sharma@example.com"},
        {"name": "Dr. Meera Nair", "phone": "+919800000103", "email": "meera.nair@example.com"},
    ):
        client.post("/api/v1/contacts", json=cp)

    # 1. Run unseen_eval_template.json through the repaired eval_human_speech runner
    fixture_path = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "unseen_eval_template.json"
    rc = ehs._run_unseen_json(client, fixture_path, verify_side_effects=True, seed_contacts=False)
    assert rc == 0

    # 2. Verify persisted CalendarEvent from qa_sample_01 + qa_sample_02 is at 3:00 PM IST (NOT 2:00 PM)
    events = client.get("/api/v1/calendar/events").json()
    assert len(events) == 1
    ev_local = datetime.fromisoformat(events[0]["start_at_utc"]).astimezone(ZoneInfo("Asia/Kolkata"))
    assert ev_local.hour == 15 and ev_local.minute == 0

    # 3. Verify AM preservation when initial plan was 2:00 AM + "2 nahi 3 baje kar dena." -> 3:00 AM
    p_am = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Tomorrow 2 AM doctor appointment add karo", "timezone": "Asia/Kolkata", "force_new_plan": True},
    ).json()["plan"]
    client.post(f"/api/v1/plans/{p_am['id']}/approve", json={"plan_version": 1, "decision": "approved"})
    p_am_corr = client.post(
        "/api/v1/commands/interpret",
        json={"text": "2 nahi 3 baje kar dena.", "session_id": p_am["session_id"]},
    )
    assert p_am_corr.status_code == 200
    assert p_am_corr.json()["outcome"] == "plan_updated"
    p_am_v2 = p_am_corr.json()["plan"]
    assert p_am_v2["current_version"] == 2
    assert p_am_v2["status"] == "awaiting_approval"
    assert client.post(f"/api/v1/plans/{p_am['id']}/execute", json={"plan_version": 1}).status_code == 409
    am_local = datetime.fromisoformat(p_am_v2["actions"][0]["params"]["start_at_utc"]).astimezone(ZoneInfo("Asia/Kolkata"))
    assert am_local.hour == 3 and am_local.minute == 0

    # 4. Verify completed plan rejects follow-up correction safely
    client.post(f"/api/v1/plans/{p_am['id']}/approve", json={"plan_version": 2, "decision": "approved"})
    client.post(f"/api/v1/plans/{p_am['id']}/execute", json={"plan_version": 2})
    after_done = client.post(
        "/api/v1/commands/interpret",
        json={"text": "3 nahi 4 baje kar dena.", "session_id": p_am["session_id"]},
    )
    assert after_done.status_code in {403, 422}


@pytest.mark.unit
def test_hybrid_arbitration_blocks_llm_degradations_and_preserves_rescues(monkeypatch: pytest.MonkeyPatch):
    ref = datetime(2026, 11, 28, 4, 30, tzinfo=timezone.utc)
    svc = IntelligenceService(Settings(llm_provider="llama_server", enable_deterministic_fast_path=False))
    monkeypatch.setattr(svc.provider, "get_status", lambda: type("S", (), {"state": "ready"})())

    # 1. BH-011: ICS-only export must NOT be polluted with spurious calendar_create_event
    bh011_text = "Kal wali physiotherapy appointment ka ICS file export bana do"
    monkeypatch.setattr(
        svc.provider,
        "infer_structured",
        lambda _p: IntelligenceOutput(
            kind="new_plan",
            interpretation_mode="local_llm",
            language_detected="hinglish",
            summary="Cal + ICS",
            actions=[
                ProposedActionSpec(ref_id="a1", action_type="calendar_create_event", params={"title": "Physio", "duration_minutes": 60, "timezone": "Asia/Kolkata"}, human_title="Cal", human_description="Cal"),
                ProposedActionSpec(ref_id="a2", action_type="calendar_export_ics", params={"source_action_ref": "a1", "title": "Physio"}, depends_on_refs=["a1"], data_dependency_refs=["a1"], human_title="ICS", human_description="ICS"),
            ],
        ),
    )
    out_011 = svc.interpret(bh011_text, ref, "Asia/Kolkata", [])
    assert [a.action_type for a in out_011.actions] == ["calendar_export_ics"]

    # 2. BH-054: Devanagari WhatsApp message body after 'कि' must NOT trigger calendar_create_event
    bh054_text = "रविंद्र जोशी को व्हाट्सऐप मैसेज तैयार करो कि कल सुबह दस बजे घर आ जाना"
    monkeypatch.setattr(
        svc.provider,
        "infer_structured",
        lambda _p: IntelligenceOutput(
            kind="new_plan",
            interpretation_mode="local_llm",
            language_detected="hi",
            summary="Cal + WA",
            actions=[
                ProposedActionSpec(ref_id="a1", action_type="calendar_create_event", params={"title": "Home", "duration_minutes": 60, "timezone": "Asia/Kolkata"}, human_title="Cal", human_description="Cal"),
                ProposedActionSpec(ref_id="a2", action_type="whatsapp_prepare", params={"recipient_query": "रविंद्र जोशी", "message": "कल सुबह दस बजे घर आ जाना"}, human_title="WA", human_description="WA"),
            ],
        ),
    )
    out_054 = svc.interpret(bh054_text, ref, "Asia/Kolkata", [])
    assert [a.action_type for a in out_054.actions] == ["whatsapp_prepare"]

    # 3. BH-062: Swiggy food order stays unsupported even if LLM proposes task_create
    bh062_text = "Order two masala dosas and a filter coffee from Swiggy for dinner"
    monkeypatch.setattr(
        svc.provider,
        "infer_structured",
        lambda _p: IntelligenceOutput(
            kind="new_plan",
            interpretation_mode="local_llm",
            language_detected="en",
            summary="Task",
            actions=[ProposedActionSpec(ref_id="a1", action_type="task_create", params={"title": "Order Dosas"}, human_title="Task", human_description="Task")],
        ),
    )
    out_062 = svc.interpret(bh062_text, ref, "Asia/Kolkata", [])
    assert out_062.kind == "unsupported"

    # 4. BH2-031: Devanagari full-negative refusal stays unsupported even if LLM proposes whatsapp_prepare
    bh2_031_text = "रहने दो, आज कुछ भी सेव मत करो और किसी को कोई मैसेज नहीं भेजना है।"
    monkeypatch.setattr(
        svc.provider,
        "infer_structured",
        lambda _p: IntelligenceOutput(
            kind="new_plan",
            interpretation_mode="local_llm",
            language_detected="hi",
            summary="WA",
            actions=[ProposedActionSpec(ref_id="a1", action_type="whatsapp_prepare", params={"recipient_query": "unknown", "message": "hi"}, human_title="WA", human_description="WA")],
        ),
    )
    out_031 = svc.interpret(bh2_031_text, ref, "Asia/Kolkata", [])
    assert out_031.kind == "unsupported"

    # 5. sec10_06: Genuine LLM rescue preserved when deterministic is incomplete ("Create three tasks...")
    sec10_06_text = "Create three tasks, move the second one to Friday and delete the first."
    monkeypatch.setattr(
        svc.provider,
        "infer_structured",
        lambda _p: IntelligenceOutput(
            kind="new_plan",
            interpretation_mode="local_llm",
            language_detected="en",
            summary="Two tasks",
            actions=[
                ProposedActionSpec(ref_id="a1", action_type="task_create", params={"title": "Task 1"}, human_title="T1", human_description="T1"),
                ProposedActionSpec(ref_id="a2", action_type="task_create", params={"title": "Task 2"}, human_title="T2", human_description="T2"),
            ],
        ),
    )
    out_sec10 = svc.interpret(sec10_06_text, ref, "Asia/Kolkata", [])
    assert [a.action_type for a in out_sec10.actions] == ["task_create", "task_create"]

    # 6. Material disagreement on incomplete deterministic candidate clarifies instead of blindly merging
    ambig_det = parse_command_deterministic("Tomorrow 8 o'clock reminder", ref, "Asia/Kolkata", [])
    conflict_llm = IntelligenceOutput(
        kind="new_plan",
        interpretation_mode="local_llm",
        language_detected="en",
        summary="Cal",
        actions=[ProposedActionSpec(ref_id="a1", action_type="calendar_create_event", params={"title": "Meeting"}, human_title="Cal", human_description="Cal")],
    )
    arbitrated = _apply_post_llm_safety_guards("Tomorrow 8 o'clock reminder or meeting", conflict_llm, ambig_det)
    assert [a.action_type for a in arbitrated.actions] == ["reminder_create"]
    assert "uncertainty_prompt" in arbitrated.actions[0].params


@pytest.mark.unit
def test_packaged_benchmark_manifest_checksums_and_separation():
    manifest_path = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "benchmarks" / "manifest.json"
    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    import hashlib

    for key in ("frozen_116", "regression_64", "holdout_v2_48"):
        entry = manifest["datasets"][key]
        fpath = manifest_path.parent / entry["file"]
        assert fpath.exists()
        assert hashlib.sha256(fpath.read_bytes()).hexdigest() == entry["sha256"]
    assert manifest["datasets"]["holdout_v2_48"]["exposure_classification"] == "EXPOSED_REGRESSION_SET"


@pytest.mark.unit
def test_single_action_negation_with_reminder_not_treated_as_full_refusal():
    ref = datetime(2026, 4, 5, 9, 0, tzinfo=timezone.utc)
    # BH-040 regression: "mat karo" inside WhatsApp negation must not trigger full-plan refusal
    out = parse_command_deterministic(
        "रमेश को व्हाट्सऐप मत करो, केवल शाम छह बजे उसे फोन करने का रिमाइंडर लगा दो",
        ref,
        "Asia/Kolkata",
        [],
    )
    assert out.kind == "new_plan"
    assert [a.action_type for a in out.actions] == ["reminder_create"]
    assert "रमेश" in out.excluded_recipients


@pytest.mark.unit
def test_guarded_hybrid_preserves_complete_deterministic_and_ambiguity_flags(monkeypatch):
    from app.intelligence.llm_adapter import IntelligenceService

    svc = IntelligenceService()
    ref = datetime(2026, 4, 5, 9, 0, tzinfo=timezone.utc)
    # Incomplete deterministic (meridiem ambiguous) where LLM has matching action type but drops time_ambiguous/hour_hint
    text = "Kal 8 baje reminder lagao"
    monkeypatch.setattr(
        svc.provider,
        "infer_structured",
        lambda _p: IntelligenceOutput(
            kind="new_plan",
            interpretation_mode="local_llm",
            language_detected="hinglish",
            summary="Reminder",
            actions=[
                ProposedActionSpec(
                    ref_id="a1",
                    action_type="reminder_create",
                    params={"title": "Reminder"},
                    human_title="Set reminder",
                    human_description="Reminder",
                )
            ],
        ),
    )
    out = svc.interpret(text, ref, "Asia/Kolkata", [])
    assert [a.action_type for a in out.actions] == ["reminder_create"]
    assert out.actions[0].params.get("time_ambiguous") is True
    assert out.actions[0].params.get("hour_hint") == 8

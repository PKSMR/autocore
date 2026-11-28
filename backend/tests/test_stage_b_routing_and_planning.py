from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session

from app.intelligence.fallback_parser import parse_command_deterministic
from app.intelligence.llm_adapter import IntelligenceService
from app.intelligence.router_service import route_utterance
from app.persistence.database import get_session_factory
from app.persistence.models import (
    CalendarEvent,
    ConversationSession,
    InstallationPreference,
    new_id,
)
from app.planning.engine import (
    check_plan_calendar_conflicts,
    create_plan_from_intelligence,
    resolve_effective_duration_minutes,
    resolve_effective_reminder_offset,
    resolve_effective_timezone,
)
from app.schemas.intelligence import IntelligenceOutput, ProposedActionSpec
from app.services.plans import build_action_explanation, build_plan_explanation, serialize_plan


@pytest.fixture()
def db_session(client) -> Session:
    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        yield db
        db.commit()
    finally:
        db.close()


@pytest.mark.unit
def test_stage_b_router_navigate_whitelist_and_quoted_immunity():
    cases = [
        ("Open calendar", "calendar"),
        ("Mere tasks dikhao", "tasks"),
        ("Contacts kholo", "contacts"),
        ("History dikhao", "history"),
        ("Settings kholo", "settings"),
        ("Ghar wale page par jao", "home"),
        ("Show reminders", "reminders"),
        ("कैलेंडर खोलो", "calendar"),
        ("टास्क दिखाओ", "tasks"),
        ("रिमाइंडर खोलो", "reminders"),
        ("सेटिंग्स खोलो", "settings"),
        ("इतिहास दिखाओ", "history"),
    ]
    for phrase, expected_target in cases:
        res = route_utterance(phrase)
        assert res.route_type == "navigate", phrase
        assert res.is_read_only is True
        assert res.navigate is not None
        assert res.navigate.target == expected_target

    # Quoted-text immunity: phrases inside quotes MUST NOT trigger navigation
    for quoted_cmd in [
        'Message Aman "open calendar"',
        "WhatsApp Priya 'settings kholo'",
        'Email Rahul "mere tasks dikhao"',
        'Create task "open settings"',
    ]:
        res = route_utterance(quoted_cmd)
        assert res.route_type == "plan_or_correction", quoted_cmd
        assert res.navigate is None


@pytest.mark.unit
def test_stage_b_router_voice_auth_grammar_and_guards():
    active_summary = {
        "plan_id": "pln_1",
        "version": 1,
        "has_editable_actions": True,
        "actions": [
            {"id": "act_cal", "action_type": "calendar_create_event", "status": "awaiting_approval", "title": "Doctor Appointment"},
            {"id": "act_rem1", "action_type": "reminder_create", "status": "awaiting_approval", "title": "Reminder: 15 min"},
        ],
    }

    # 1. Valid voice_auth commands ONLY when has_active_plan=True and active_plan_id provided
    expected = [
        ("Plan approve karo", "approve_all"),
        ("Sab approve karo", "approve_all"),
        ("Is reminder ko reject karo", "reject_action"),
        ("Approve calendar event", "approve_action"),
        ("Plan cancel karo", "cancel_plan"),
        ("Nahi, ruk jao", "cancel_plan"),
        ("Execute approved actions", "execute_plan"),
        ("Abhi execute mat karo", "defer_execute"),
        ("Plan phir se padho", "read_again"),
    ]
    for phrase, expected_dec in expected:
        res = route_utterance(
            phrase,
            has_active_plan=True,
            active_plan_id="pln_1",
            active_plan_summary=active_summary,
        )
        assert res.route_type == "voice_auth", phrase
        assert res.voice_auth is not None
        assert res.voice_auth.decision == expected_dec
        assert res.voice_auth.plan_id == "pln_1"

    # Single-candidate action targeting resolves exact action ID
    rem_rej = route_utterance(
        "Is reminder ko reject karo",
        has_active_plan=True,
        active_plan_id="pln_1",
        active_plan_summary=active_summary,
    )
    assert rem_rej.voice_auth is not None
    assert rem_rej.voice_auth.target_action_type == "reminder_create"
    assert rem_rej.voice_auth.target_action_ids == ["act_rem1"]
    assert rem_rej.voice_auth.needs_disambiguation is False

    # Multi-candidate disambiguation
    multi_summary = {
        "plan_id": "pln_2",
        "version": 1,
        "has_editable_actions": True,
        "actions": [
            {"id": "act_r1", "action_type": "reminder_create", "status": "awaiting_approval", "title": "Reminder 15m"},
            {"id": "act_r2", "action_type": "reminder_create", "status": "awaiting_approval", "title": "Reminder 60m"},
        ],
    }
    multi_rej = route_utterance(
        "Is reminder ko reject karo",
        has_active_plan=True,
        active_plan_id="pln_2",
        active_plan_summary=multi_summary,
    )
    assert multi_rej.route_type == "voice_auth"
    assert multi_rej.voice_auth is not None
    assert multi_rej.voice_auth.decision == "reject_action"
    assert multi_rej.voice_auth.needs_disambiguation is True
    assert multi_rej.voice_auth.target_action_ids == ["act_r1", "act_r2"]
    assert len(multi_rej.voice_auth.candidates) == 2

    # 2. Invalid without active plan / active_plan_id
    for phrase, _ in expected:
        res_no_plan = route_utterance(phrase, has_active_plan=False, active_plan_id=None)
        assert res_no_plan.route_type != "voice_auth", phrase
        res_missing_id = route_utterance(phrase, has_active_plan=True, active_plan_id=None)
        assert res_missing_id.route_type != "voice_auth", phrase

    # 3. Generic "yes" / "haan" MUST be rejected with non-mutating voice_auth decision="rejected"
    for generic_yes in ("yes", "haan", "ok", "हाँ"):
        r_no_ctx = route_utterance(generic_yes, has_active_plan=True, active_plan_id="pln_1", explicit_confirmation_context=False)
        assert r_no_ctx.route_type == "voice_auth"
        assert r_no_ctx.voice_auth is not None
        assert r_no_ctx.voice_auth.decision == "rejected"
        assert r_no_ctx.is_read_only is True
        assert r_no_ctx.requires_confirmation is False
        assert r_no_ctx.rejection_reason is not None

        r_no_plan = route_utterance(generic_yes, has_active_plan=False, active_plan_id=None)
        assert r_no_plan.route_type == "voice_auth"
        assert r_no_plan.voice_auth is not None
        assert r_no_plan.voice_auth.decision == "rejected"
        assert r_no_plan.is_read_only is True
        assert r_no_plan.requires_confirmation is False
        assert r_no_plan.rejection_reason is not None

        det = parse_command_deterministic(generic_yes, datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc))
        assert det.kind == "unsupported"

    # 4. Approve and execute combined MUST be kept separate
    combined = route_utterance(
        "Approve and execute the plan",
        has_active_plan=True,
        active_plan_id="pln_1",
        active_plan_summary=active_summary,
    )
    assert combined.route_type == "voice_auth"
    assert combined.voice_auth is not None
    assert combined.voice_auth.decision == "rejected"
    assert combined.voice_auth.approve_execute_separated is True

    # 5. Quoted-text immunity for voice_auth
    for quoted in (
        'Message Aman "sab approve karo"',
        'Email Priya "plan cancel karo"',
        'WhatsApp Aman "execute approved actions"',
    ):
        q_res = route_utterance(quoted, has_active_plan=True, active_plan_id="pln_1", active_plan_summary=active_summary)
        assert q_res.route_type == "plan_or_correction", quoted
        assert q_res.voice_auth is None


@pytest.mark.unit
def test_stage_b_router_retrieve_all_five_domains_en_hi_hinglish():
    cases = [
        # Calendar
        ("Kal meri kya meetings hain?", "calendar", "tomorrow", None, None),
        ("Aaj meri appointments dikhao", "calendar", "today", None, None),
        ("Meri next appointment kab hai?", "calendar", "upcoming", None, None),
        ("Is hafte kitne events hain?", "calendar", "this_week", None, None),
        ("What meetings do I have tomorrow?", "calendar", "tomorrow", None, None),
        ("कल मेरी क्या मीटिंग्स हैं?", "calendar", "tomorrow", None, None),
        # Tasks
        ("Mere pending tasks batao", "tasks", "all", "pending", None),
        ("Aaj kaunse tasks complete karne hain?", "tasks", "today", "pending", None),
        ("Maine kya complete kar liya?", "tasks", "recent", "completed", None),
        ("मेरे पेंडिंग टास्क बताओ", "tasks", "all", "pending", None),
        # Reminders
        ("Agla reminder kab hai?", "reminders", "upcoming", "scheduled", None),
        ("Mere aaj ke reminders dikhao", "reminders", "today", None, None),
        ("Kaunse reminders overdue hain?", "reminders", "overdue", "overdue", None),
        ("कौनसे रिमाइंडर ओवरड्यू हैं?", "reminders", "overdue", "overdue", None),
        # Drafts
        ("Aman ke liye kya message draft banaya tha?", "drafts", "recent", None, "Aman"),
        ("Mere recent email drafts dikhao", "drafts", "recent", None, None),
        # History
        ("Maine abhi kya kiya?", "history", "recent", None, None),
        ("Last plan ka result kya tha?", "history", "recent", None, None),
    ]
    for phrase, dom, scope, st_filter, ent in cases:
        res = route_utterance(phrase)
        assert res.route_type == "retrieve", phrase
        assert res.is_read_only is True
        assert res.requires_confirmation is False
        assert res.retrieve is not None
        assert res.retrieve.query_domain == dom, phrase
        assert res.retrieve.date_scope == scope, phrase
        assert res.retrieve.status_filter == st_filter, phrase
        assert res.retrieve.entity_query == ent, phrase


@pytest.mark.unit
def test_stage_b_router_briefing_undo_record_edit_and_plan_or_correction():
    # Briefing
    for b_text in (
        "daily briefing",
        "aaj ka briefing",
        "morning briefing",
        "subah ka briefing",
        "aaj kya hai mera",
        "आज का ब्रीफिंग",
    ):
        res = route_utterance(b_text)
        assert res.route_type == "briefing", b_text
        assert res.is_read_only is True
        assert res.briefing is not None

    assert route_utterance('Create task "daily briefing"').route_type == "plan_or_correction"

    # Undo
    undo_cases = [
        ("undo last task", "task"),
        ("aakhri task wapas lo", "task"),
        ("undo that reminder", "reminder"),
        ("revert last created event", "calendar_event"),
        ("task completion wapas lo", "task_completion"),
    ]
    for u_text, u_target in undo_cases:
        res = route_utterance(u_text)
        assert res.route_type == "undo", u_text
        assert res.undo is not None
        assert res.undo.target_type == u_target

    # Active plan time-revert stays plan_or_correction
    active_cal = {
        "plan_id": "pln_c",
        "version": 2,
        "has_editable_actions": True,
        "actions": [{"id": "a1", "action_type": "calendar_create_event", "status": "awaiting_approval", "title": "Doctor"}],
    }
    assert route_utterance(
        "Pehle wala time wapas kar do",
        has_active_plan=True,
        active_plan_id="pln_c",
        active_plan_summary=active_cal,
    ).route_type == "plan_or_correction"

    # Record edit (5 operations)
    ref = datetime(2026, 11, 28, 4, 30, tzinfo=timezone.utc)
    reopen = route_utterance("reopen task Buy Groceries", reference_now_utc=ref)
    assert reopen.route_type == "record_edit" and reopen.record_edit.edit_type == "task_reopen"
    assert reopen.record_edit.target_query == "Buy Groceries"

    rename = route_utterance("rename task Buy Groceries to Buy Organic Groceries", reference_now_utc=ref)
    assert rename.route_type == "record_edit" and rename.record_edit.edit_type == "task_rename"
    assert rename.record_edit.target_query == "Buy Groceries"
    assert rename.record_edit.new_title == "Buy Organic Groceries"

    cal_res = route_utterance("reschedule my dentist appointment to tomorrow 4 PM", reference_now_utc=ref, tz_name="Asia/Kolkata")
    assert cal_res.route_type == "record_edit" and cal_res.record_edit.edit_type == "calendar_reschedule"
    assert cal_res.record_edit.target_query == "dentist"
    assert cal_res.record_edit.resolved_start_at_utc is not None

    rem_res = route_utterance("reschedule reminder Take Medicines to tomorrow 9 AM", reference_now_utc=ref, tz_name="Asia/Kolkata")
    assert rem_res.route_type == "record_edit" and rem_res.record_edit.edit_type == "reminder_reschedule"
    assert rem_res.record_edit.target_query == "Take Medicines"
    assert rem_res.record_edit.resolved_start_at_utc is not None

    rem_can = route_utterance("cancel reminder Take Medicines", reference_now_utc=ref)
    assert rem_can.route_type == "record_edit" and rem_can.record_edit.edit_type == "reminder_cancel"
    assert rem_can.record_edit.target_query == "Take Medicines"

    # Normal plan_or_correction via IntelligenceService.route
    svc = IntelligenceService()
    try:
        plan_route = svc.route("Kal subah 10 baje doctor appointment add karo")
        assert plan_route.route_type == "plan_or_correction"
    finally:
        svc.close()


@pytest.mark.unit
def test_stage_b_preference_precedence_and_explicit_override(db_session: Session):
    # 1. Pure precedence helpers
    mock_prefs = SimpleNamespace(
        timezone="America/New_York",
        default_event_duration_minutes=45,
        default_reminder_offset_minutes=20,
    )
    assert resolve_effective_timezone("Europe/London", "Asia/Kolkata", mock_prefs) == ("Europe/London", "explicit_instruction")
    assert resolve_effective_timezone(None, "Asia/Kolkata", mock_prefs) == ("Asia/Kolkata", "contextual_correction")
    assert resolve_effective_timezone(None, None, mock_prefs) == ("America/New_York", "user_preference")
    assert resolve_effective_timezone(None, None, None, "Asia/Kolkata") == ("Asia/Kolkata", "safe_default")

    assert resolve_effective_duration_minutes(30, 90, mock_prefs) == (30, "explicit_instruction")
    assert resolve_effective_duration_minutes(None, 90, mock_prefs) == (90, "contextual_correction")
    assert resolve_effective_duration_minutes(None, None, mock_prefs) == (45, "user_preference")
    assert resolve_effective_duration_minutes(None, None, None) == (60, "safe_default")

    assert resolve_effective_reminder_offset(15, 30, mock_prefs) == (15, "explicit_instruction")
    assert resolve_effective_reminder_offset(None, 30, mock_prefs) == (30, "contextual_correction")
    assert resolve_effective_reminder_offset(None, None, mock_prefs) == (20, "user_preference")
    assert resolve_effective_reminder_offset(None, None, None, safe_default=60) == (60, "safe_default")
    assert resolve_effective_reminder_offset(None, None, None, safe_default=None) == (None, "clarification")

    # 2. Plan creation applies InstallationPreference timezone when omitted and never overrides explicit user duration
    pref_row = InstallationPreference(id="default", timezone="America/New_York")
    db_session.add(pref_row)
    ses = ConversationSession(title="Pref test")
    db_session.add(ses)
    db_session.flush()

    ref = datetime(2026, 11, 28, 4, 30, tzinfo=timezone.utc)
    intel_explicit = parse_command_deterministic(
        "Tomorrow at 10 AM block 45 minutes for dentist appointment and remind me 15 minutes before",
        ref,
        "Asia/Kolkata",
        [],
    )
    plan = create_plan_from_intelligence(db_session, ses, "explicit duration", "", intel_explicit)
    assert plan.timezone == "America/New_York"  # from InstallationPreference when tz_name omitted
    cal_act = next(a for a in plan.actions if a.action_type == "calendar_create_event")
    rem_act = next(a for a in plan.actions if a.action_type == "reminder_create")
    assert json.loads(cal_act.params_json)["duration_minutes"] == 45  # explicit 45 NOT overridden by 60
    assert json.loads(rem_act.params_json)["offset_minutes"] == 15  # explicit 15 NOT overridden

    # 3. Omitted duration & offset fall back to configured preferences without overriding explicit commands
    setattr(pref_row, "default_event_duration_minutes", 90)
    setattr(pref_row, "default_reminder_offset_minutes", 20)
    intel_omitted = parse_command_deterministic(
        "Tomorrow at 11 AM doctor appointment add karo aur reminder laga dena",
        ref,
        "Asia/Kolkata",
        [],
    )
    plan_pref = create_plan_from_intelligence(db_session, ses, "omitted dur+offset", "", intel_omitted)
    cal_pref = next(a for a in plan_pref.actions if a.action_type == "calendar_create_event")
    rem_pref = next(a for a in plan_pref.actions if a.action_type == "reminder_create")
    assert json.loads(cal_pref.params_json)["duration_minutes"] == 90
    assert json.loads(rem_pref.params_json)["offset_minutes"] == 20


@pytest.mark.unit
def test_stage_b_calendar_conflict_detection_all_overlaps_and_cancelled(db_session: Session):
    # Existing active event: 10:00 - 11:00 UTC on 2026-12-01
    existing_active = CalendarEvent(
        id=new_id("evt"),
        title="Team Sync",
        start_at_utc=datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc),
        end_at_utc=datetime(2026, 12, 1, 11, 0, tzinfo=timezone.utc),
        timezone="UTC",
        ics_uid="uid-active-1",
    )
    db_session.add(existing_active)
    db_session.flush()

    def _spec(ref_id: str, start_h: int, start_m: int, dur_m: int) -> ProposedActionSpec:
        s = datetime(2026, 12, 1, start_h, start_m, tzinfo=timezone.utc)
        e = s + timedelta(minutes=dur_m)
        return ProposedActionSpec(
            ref_id=ref_id,
            action_type="calendar_create_event",
            params={
                "title": f"Prop {ref_id}",
                "start_at_utc": s.isoformat(),
                "end_at_utc": e.isoformat(),
                "duration_minutes": dur_m,
                "timezone": "UTC",
            },
            human_title=f"Prop {ref_id}",
            human_description=f"Prop {ref_id}",
        )

    exact = _spec("exact", 10, 0, 60)          # [10:00, 11:00) -> conflict
    partial = _spec("partial", 10, 30, 60)     # [10:30, 11:30) -> conflict
    contained = _spec("contained", 10, 15, 30) # [10:15, 10:45) -> conflict
    containing = _spec("containing", 9, 0, 180)# [09:00, 12:00) -> conflict
    adjacent = _spec("adjacent", 11, 0, 60)    # [11:00, 12:00) -> NO conflict

    conflicts = check_plan_calendar_conflicts(
        db_session,
        [exact, partial, contained, containing, adjacent],
    )
    assert set(conflicts.keys()) == {"exact", "partial", "contained", "containing"}
    assert "adjacent" not in conflicts
    assert "conflict_warning" in exact.params
    assert "Team Sync" in exact.params["conflict_warning"]
    assert "conflict_warning" not in adjacent.params

    # Verify plan creation attaches conflict_warning in serialized response without rescheduling existing event
    ses = ConversationSession(title="Conflict plan")
    db_session.add(ses)
    db_session.flush()
    intel = IntelligenceOutput(
        kind="new_plan",
        interpretation_mode="deterministic_fallback",
        language_detected="en",
        summary="Schedule overlapping call",
        actions=[_spec("a1", 10, 30, 60)],
    )
    plan = create_plan_from_intelligence(db_session, ses, "Schedule call", "UTC", intel)
    serialized = serialize_plan(plan)
    assert "conflict_warning" in serialized.actions[0].params
    assert "Team Sync" in serialized.actions[0].params["conflict_warning"]
    # Existing event was NOT silently rescheduled
    db_session.refresh(existing_active)
    assert existing_active.start_at_utc.replace(tzinfo=timezone.utc) == datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    assert existing_active.end_at_utc.replace(tzinfo=timezone.utc) == datetime(2026, 12, 1, 11, 0, tzinfo=timezone.utc)

    # Cancelled event is ignored when status == "cancelled" is present on CalendarEvent
    setattr(existing_active, "status", "cancelled")
    assert check_plan_calendar_conflicts(db_session, [_spec("after_cancel", 10, 0, 60)]) == {}


@pytest.mark.unit
def test_stage_b_explainability_fields_and_truthful_handoff(db_session: Session):
    ses = ConversationSession(title="Explainability test")
    db_session.add(ses)
    db_session.flush()

    ref = datetime(2026, 11, 28, 4, 30, tzinfo=timezone.utc)
    intel = parse_command_deterministic(
        "Tomorrow 10 AM doctor appointment add karo, 30 min pehle reminder, and WhatsApp +919800000101 ko bata do",
        ref,
        "Asia/Kolkata",
        [],
    )
    plan = create_plan_from_intelligence(db_session, ses, "doctor + rem + wa", "Asia/Kolkata", intel)

    exp_en = build_plan_explanation(plan, db=db_session, lang="en")
    exp_hi = build_plan_explanation(plan, db=db_session, lang="hi")

    for exp in (exp_en, exp_hi):
        assert set(["understood_summary", "dependencies_summary", "handoff_notice", "reversible", "next_step"]).issubset(exp.keys())
        assert "understood_summary_en" in exp and "understood_summary_hi" in exp
        assert "handoff_notice_en" in exp and "handoff_notice_hi" in exp
        assert isinstance(exp["reversible"], bool)
        # No raw chain-of-thought leaks
        assert "<think>" not in exp["understood_summary"]

    # Truthful handoff notice for WhatsApp draft (never claims sent)
    assert "not" in exp_en["handoff_notice"].lower() or "nothing is sent automatically" in exp_en["handoff_notice"].lower()
    assert "send" in exp_en["handoff_notice"].lower()
    # Plan includes whatsapp_prepare (not auto-reversible once handed off)
    assert exp_en["reversible"] is False

    # Per-action explanation on serialized plan
    serialized = serialize_plan(plan)
    actions_by_type = {a.action_type: a for a in serialized.actions}
    cal_exp = actions_by_type["calendar_create_event"].params["explanation"]
    rem_exp = actions_by_type["reminder_create"].params["explanation"]
    wa_exp = actions_by_type["whatsapp_prepare"].params["explanation"]

    assert cal_exp["reversible"] is True
    assert rem_exp["reversible"] is True
    assert "Uses result from:" in rem_exp["dependencies_summary"]
    assert wa_exp["reversible"] is False
    assert "nothing is sent automatically" in wa_exp["handoff_notice"].lower()

    # Pure action explanation helper check
    cal_rec = next(a for a in plan.actions if a.action_type == "calendar_create_event")
    act_exp_hi = build_action_explanation(cal_rec, {a.id: a for a in plan.actions}, plan.timezone, lang="hi")
    assert "लोकल" in act_exp_hi["handoff_notice"]

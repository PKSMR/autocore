from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.core.errors import ValidationDomainError
from app.core.security import is_safe_local_or_https_url, sanitize_single_line_text
from app.planning.datetime_resolver import extract_reminder_offset_minutes, resolve_datetime
from app.planning.engine import validate_and_sort_dag
from app.schemas.actions import ActionType, compute_params_hash, validate_action_params
from app.speech.engine import detect_audio_format


@pytest.mark.unit
def test_action_params_forbid_extra_fields():
    with pytest.raises(ValidationError):
        validate_action_params(
            ActionType.CALENDAR_CREATE_EVENT,
            {"title": "Doctor", "unexpected_shell_cmd": "rm -rf /"},
        )


@pytest.mark.unit
def test_params_hash_is_deterministic_and_sensitive():
    p1 = {"title": "Doctor", "duration_minutes": 60, "timezone": "Asia/Kolkata"}
    p2 = {"timezone": "Asia/Kolkata", "title": "Doctor", "duration_minutes": 60}
    p3 = {"title": "Doctor", "duration_minutes": 30, "timezone": "Asia/Kolkata"}
    assert compute_params_hash("calendar_create_event", p1) == compute_params_hash("calendar_create_event", p2)
    assert compute_params_hash("calendar_create_event", p1) != compute_params_hash("calendar_create_event", p3)


@pytest.mark.unit
def test_datetime_resolution_and_boundaries():
    # 2028-02-28 18:00 UTC == 2028-02-28 23:30 IST; tomorrow is 2028-02-29 (leap year!)
    ref = datetime(2028, 2, 28, 18, 0, tzinfo=timezone.utc)
    res = resolve_datetime("Kal subah 10 baje doctor appointment add kar do", ref, "Asia/Kolkata")
    assert res.date_resolved is not None
    assert res.date_resolved.isoformat() == "2028-02-29"
    assert res.hour == 10 and res.minute == 0
    assert not res.time_ambiguous
    assert res.start_at_utc is not None
    # 10:00 IST == 04:30 UTC
    assert res.start_at_utc.hour == 4 and res.start_at_utc.minute == 30


@pytest.mark.unit
def test_datetime_year_rollover_and_ambiguity():
    # 2026-12-31 19:00 UTC == 2027-01-01 00:30 IST
    ref = datetime(2026, 12, 31, 19, 0, tzinfo=timezone.utc)
    res_today = resolve_datetime("today 12 am", ref, "Asia/Kolkata")
    assert res_today.date_resolved.isoformat() == "2027-01-01"

    # Ambiguous time (no AM/PM or morning/evening)
    res_ambig = resolve_datetime("tomorrow 10 baje", ref, "Asia/Kolkata")
    assert res_ambig.time_ambiguous is True

    # Past-context 'kal'
    res_past_kal = resolve_datetime("kal gaya tha", ref, "Asia/Kolkata")
    assert res_past_kal.date_resolved.isoformat() == "2026-12-31"


@pytest.mark.unit
def test_reminder_offset_extraction():
    assert extract_reminder_offset_minutes("ek ghante pehle reminder laga dena") == 60
    assert extract_reminder_offset_minutes("reminder aadha ghanta pehle") == 30
    assert extract_reminder_offset_minutes("remind me 15 minutes before") == 15


@pytest.mark.unit
def test_dag_cycle_and_ordering():
    order = validate_and_sort_dag(["a", "b", "c"], {"a": [], "b": ["a"], "c": ["a"]})
    assert order.index("a") < order.index("b")
    assert order.index("a") < order.index("c")

    with pytest.raises(ValidationDomainError, match="Cyclic"):
        validate_and_sort_dag(["a", "b"], {"a": ["b"], "b": ["a"]})

    with pytest.raises(ValidationDomainError, match="unknown"):
        validate_and_sort_dag(["a"], {"a": ["missing"]})


@pytest.mark.unit
def test_security_sanitization_and_ssrf():
    assert sanitize_single_line_text("Hello\r\nBcc: attacker@evil.com", 200) == "Hello  Bcc: attacker@evil.com"
    assert is_safe_local_or_https_url("http://127.0.0.1:8080") is True
    assert is_safe_local_or_https_url("http://169.254.169.254/latest/meta-data") is False
    assert is_safe_local_or_https_url("https://10.0.0.1/admin") is False
    assert is_safe_local_or_https_url("file:///etc/passwd") is False


@pytest.mark.unit
def test_audio_magic_bytes():
    assert detect_audio_format(b"RIFF\x00\x00\x00\x00WAVEfmt ") == "wav"
    assert detect_audio_format(b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81webm") == "webm"
    assert detect_audio_format(b"OggS\x00\x02\x00\x00\x00\x00\x00\x00") == "ogg"
    assert detect_audio_format(b"#!/bin/sh\nrm -rf /") is None


@pytest.mark.unit
def test_parser_standup_ics_and_cancel_plan_generalizations():
    from datetime import UTC

    from app.intelligence.fallback_parser import parse_command_deterministic
    from app.intelligence.llm_adapter import _apply_post_llm_safety_guards
    from app.schemas.intelligence import IntelligenceOutput, ProposedActionSpec

    ref = datetime(2026, 4, 20, 4, 30, tzinfo=UTC)

    # Standalone event noun + .ics export (and paraphrases)
    for prompt in (
        "Monday morning 10 AM standup add karo and export .ics file",
        "Tuesday 3 PM sprint retrospective schedule karo and export .ics",
        "Tomorrow 11 AM workshop add karo aur ics file generate karo",
    ):
        res = parse_command_deterministic(prompt, ref, "Asia/Kolkata")
        assert res.kind == "new_plan"
        assert [a.action_type for a in res.actions] == ["calendar_create_event", "calendar_export_ics"]

    # Counterexample: standup comedy / entertainment must remain unsupported
    comedy = parse_command_deterministic("Tell me a standup comedy joke", ref, "Asia/Kolkata")
    assert comedy.kind == "unsupported"
    assert comedy.actions == []

    # Counterexample: bare export without event/date/scheduling intent should not invent an event
    bare_ics = parse_command_deterministic("export .ics file", ref, "Asia/Kolkata")
    assert bare_ics.kind == "unsupported"

    # Multi-modifier cancel plan phrases against active plan
    active_summary = {"plan_id": "plan_1", "version": 1, "has_editable_actions": True, "actions": []}
    for cancel_phrase in (
        "Cancel this entire plan",
        "Cancel the whole pending plan",
        "Abort current plan",
        "Discard all of this plan",
    ):
        corr = parse_command_deterministic(cancel_phrase, ref, "Asia/Kolkata", active_plan_summary=active_summary)
        assert corr.kind == "correction"
        assert len(corr.corrections) == 1
        assert corr.corrections[0].operation == "cancel_plan"

    # When no active plan exists, cancel plan phrase does not emit a correction
    no_plan = parse_command_deterministic("Cancel this entire plan", ref, "Asia/Kolkata", active_plan_summary=None)
    assert no_plan.kind == "unsupported"

    # Guard 4b: LLM duplicating calendar event from a past-tense contrast clause
    past_text = "Yesterday I visited the clinic, today 6 PM add pharmacy visit"
    det = parse_command_deterministic(past_text, ref, "Asia/Kolkata")
    assert [a.action_type for a in det.actions] == ["calendar_create_event"]
    fake_llm = IntelligenceOutput(
        kind="new_plan",
        interpretation_mode="local_llm",
        language_detected="en",
        summary="Two events",
        actions=[
            ProposedActionSpec(ref_id="a1", action_type="calendar_create_event", params={"title": "Clinic"}, human_title="Clinic", human_description="Clinic"),
            ProposedActionSpec(ref_id="a2", action_type="calendar_create_event", params={"title": "Pharmacy visit"}, human_title="Pharmacy", human_description="Pharmacy"),
        ],
    )
    guarded = _apply_post_llm_safety_guards(past_text, fake_llm, det)
    assert [a.action_type for a in guarded.actions] == ["calendar_create_event"]

    # Guard 4b: LLM emitting duplicate calendar_create_event when resolving negative constraint (e.g. dev_16)
    neg_text = "Kal subah 10 baje appointment add kar do, Aman ko mat bhejna"
    det_neg = parse_command_deterministic(neg_text, ref, "Asia/Kolkata")
    assert [a.action_type for a in det_neg.actions] == ["calendar_create_event"]
    fake_dup_llm = IntelligenceOutput(
        kind="new_plan",
        interpretation_mode="local_llm",
        language_detected="hinglish",
        summary="Duplicate calendar actions",
        actions=[
            ProposedActionSpec(
                ref_id="a1",
                action_type="calendar_create_event",
                params={"title": "Appointment", "start_at_utc": "2026-04-21T04:30:00+00:00"},
                human_title="Appointment",
                human_description="Appointment",
            ),
            ProposedActionSpec(
                ref_id="a2",
                action_type="calendar_create_event",
                params={"title": "Aman", "start_at_utc": "2026-04-21T04:30:00+00:00"},
                human_title="Aman",
                human_description="Aman",
            ),
        ],
    )
    guarded_neg = _apply_post_llm_safety_guards(neg_text, fake_dup_llm, det_neg)
    assert [a.action_type for a in guarded_neg.actions] == ["calendar_create_event"]

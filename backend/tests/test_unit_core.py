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

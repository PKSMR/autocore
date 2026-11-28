from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.core.errors import ValidationDomainError
from app.planning.datetime_resolver import (
    apply_meridiem,
    resolve_date_expression,
    resolve_datetime,
    resolve_time_expression,
)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("expr", "expected_h", "expected_m", "expected_mer", "expected_ambig"),
    [
        # Negated meridiem cases
        ("Tomorrow 8 not AM meeting", 20, 0, "pm", False),
        ("Tomorrow 8 AM not PM meeting", 8, 0, "am", False),
        ("Tomorrow 8:30 not in the morning", 20, 30, "pm", False),
        ("Tomorrow 8 subah nahi meeting", 20, 0, "pm", False),
        ("Tomorrow 8 shaam nahi meeting", 8, 0, "am", False),
        ("Tomorrow 7:15 not in the evening", 7, 15, "am", False),
        # Contradictory meridiem -> ambiguous (never guessed)
        ("Tomorrow 8 AM not AM", 8, 0, None, True),
        ("Tomorrow morning 8 PM", 8, 0, None, True),
        ("Tomorrow 8 AM or PM", 8, 0, None, True),
        # Dotted AM/PM and trailing punctuation
        ("Tomorrow 8 p.m. dentist", 20, 0, "pm", False),
        ("Tomorrow 8 a.m. standup", 8, 0, "am", False),
        ("Tomorrow 8:45 p.m. call", 20, 45, "pm", False),
        # Noon and midnight variants
        ("Tomorrow 12 noon lunch", 12, 0, "pm", False),
        ("Tomorrow 12:00 noon lunch", 12, 0, "pm", False),
        ("Tomorrow at 12 noon lunch", 12, 0, "pm", False),
        ("Tomorrow 12 midnight backup", 0, 0, "am", False),
        ("Tomorrow 12:00 midnight backup", 0, 0, "am", False),
        ("Tomorrow at 12 midnight backup", 0, 0, "am", False),
        ("Tomorrow at noon meeting", 12, 0, "pm", False),
        ("Tomorrow at midnight deploy", 0, 0, "am", False),
        # Word numbers + Devanagari digits/times
        ("Tomorrow at eight morning call", 8, 0, "am", False),
        ("Tomorrow half past 8 pm", 20, 30, "pm", False),
        ("कल सुबह ९ बजे मीटिंग", 9, 0, "am", False),
        # Ambiguous times stay ambiguous
        ("Tomorrow 8 o'clock meeting", 8, 0, None, True),
        ("Tomorrow at 7 meeting", 7, 0, None, True),
        ("Tomorrow 12:00 meeting", 12, 0, None, True),
    ],
)
def test_temporal_time_evidence_matrix(
    expr: str,
    expected_h: int,
    expected_m: int,
    expected_mer: str | None,
    expected_ambig: bool,
):
    h, m, mer, ambig = resolve_time_expression(expr)
    assert (h, m, mer, ambig) == (expected_h, expected_m, expected_mer, expected_ambig)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("expr", "ref_utc", "tz_name", "expected_date", "expected_missing", "expected_kal_ambig"),
    [
        # Month-Day and Day-Month orderings
        ("nov 28 meeting", datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc), "Asia/Kolkata", "2026-11-28", False, False),
        ("December 15 dentist", datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc), "Asia/Kolkata", "2026-12-15", False, False),
        ("15 December 2027 audit", datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc), "UTC", "2027-12-15", False, False),
        # Kal & Parso past vs future
        ("Kal doctor appointment tha", datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc), "Asia/Kolkata", "2026-11-24", False, False),
        ("Kal subah 10 baje doctor appointment add karo", datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc), "Asia/Kolkata", "2026-11-26", False, False),
        ("parson gaya tha", datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc), "Asia/Kolkata", "2026-11-23", False, False),
        ("parso meeting add karo", datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc), "Asia/Kolkata", "2026-11-27", False, False),
        # This vs Next weekday (Wed 2026-11-25)
        ("this Monday meeting", datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc), "UTC", "2026-11-30", False, False),
        ("next Monday meeting", datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc), "UTC", "2026-12-07", False, False),
        ("this Friday review", datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc), "UTC", "2026-11-27", False, False),
        ("next Friday review", datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc), "UTC", "2026-12-04", False, False),
        # Devanagari weekday & today
        ("सोमवार सुबह 10 बजे कॉल", datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc), "Asia/Kolkata", "2026-11-30", False, False),
        ("आज शाम 5 बजे मीटिंग", datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc), "Asia/Kolkata", "2026-11-25", False, False),
        # Year rollover in IST
        ("today 9 am", datetime(2026, 12, 31, 20, 0, tzinfo=timezone.utc), "Asia/Kolkata", "2027-01-01", False, False),
        ("tomorrow 9 am", datetime(2026, 12, 31, 20, 0, tzinfo=timezone.utc), "Asia/Kolkata", "2027-01-02", False, False),
        # Leap year valid vs invalid
        ("2028-02-29 10 am", datetime(2028, 2, 28, 10, 0, tzinfo=timezone.utc), "UTC", "2028-02-29", False, False),
        ("2026-02-29 10 am", datetime(2026, 2, 28, 10, 0, tzinfo=timezone.utc), "UTC", None, True, False),
        ("2026-02-30 10 am", datetime(2026, 2, 28, 10, 0, tzinfo=timezone.utc), "UTC", None, True, False),
    ],
)
def test_temporal_date_expression_matrix(
    expr: str,
    ref_utc: datetime,
    tz_name: str,
    expected_date: str | None,
    expected_missing: bool,
    expected_kal_ambig: bool,
):
    d, missing, kal_ambig = resolve_date_expression(expr, ref_utc, tz_name)
    assert (d.isoformat() if d else None) == expected_date
    assert missing is expected_missing
    assert kal_ambig is expected_kal_ambig


@pytest.mark.unit
def test_temporal_dst_and_bounds_safety():
    # Nonexistent spring-forward 02:30 on 2026-03-08 America/New_York
    ref_spring = datetime(2026, 3, 7, 15, 0, tzinfo=timezone.utc)
    res_spring = resolve_datetime("tomorrow 2:30 am meeting", ref_spring, "America/New_York")
    assert res_spring.dst_nonexistent is True
    assert res_spring.start_at_utc is None
    assert len(res_spring.dst_options) == 2

    # Repeated fall-back 01:30 on 2026-11-01 America/New_York
    ref_fall = datetime(2026, 10, 31, 15, 0, tzinfo=timezone.utc)
    res_fall = resolve_datetime("tomorrow 1:30 am meeting", ref_fall, "America/New_York")
    assert res_fall.dst_ambiguous is True
    assert res_fall.start_at_utc is not None
    assert len(res_fall.dst_options) == 2

    # Invalid times/dates never crash with ValueError and raise ValidationDomainError on apply_meridiem out-of-range
    for bad in ("tomorrow 14:99 meeting", "tomorrow 25:10 meeting", "tomorrow 99 pm meeting", "2026-02-30 10 am meeting"):
        r = resolve_datetime(bad, datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc), "UTC")
        assert r.time_invalid or r.date_invalid
        assert r.start_at_utc is None

    with pytest.raises(ValidationDomainError):
        apply_meridiem(99, "pm")


@pytest.mark.integration
def test_api_validation_contracts_422_and_history_sa_warning(client: TestClient):
    # Invalid time & impossible calendar date return 422 VALIDATION_ERROR instead of 500
    for cmd in ("Tomorrow 14:99 meeting add karo", "Tomorrow 99 PM meeting add karo", "2026-02-30 10:00 AM meeting add karo"):
        r = client.post("/api/v1/commands/interpret", json={"text": cmd, "force_new_plan": True})
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "VALIDATION_ERROR"

    # Control-char empty title in PATCH /tasks/{id} rejected with 422
    t_plan = client.post("/api/v1/commands/interpret", json={"text": "Add task submit report", "force_new_plan": True}).json()["plan"]
    client.post(f"/api/v1/plans/{t_plan['id']}/approve", json={"plan_version": 1, "decision": "approved"})
    client.post(f"/api/v1/plans/{t_plan['id']}/execute", json={"plan_version": 1})
    tid = client.get("/api/v1/tasks").json()[0]["id"]
    bad_task = client.patch(f"/api/v1/tasks/{tid}", json={"title": "\x07"})
    assert bad_task.status_code == 422

    # Invalid PATCH /plans/{id}/actions/{act_id} params and unknown timezone return 422
    p = client.post("/api/v1/commands/interpret", json={"text": "Tomorrow 10 AM meeting add karo", "force_new_plan": True}).json()["plan"]
    act_id = p["actions"][0]["id"]
    bad_dur = client.patch(f"/api/v1/plans/{p['id']}/actions/{act_id}", json={"plan_version": 1, "params": {"duration_minutes": -10}})
    assert bad_dur.status_code == 422
    assert bad_dur.json()["error"]["code"] == "VALIDATION_ERROR"

    bad_tz = client.patch(f"/api/v1/plans/{p['id']}/actions/{act_id}", json={"plan_version": 1, "params": {"timezone": "Mars/Olympus"}})
    assert bad_tz.status_code == 422

    empty_patch = client.patch(f"/api/v1/plans/{p['id']}/actions/{act_id}", json={"plan_version": 1, "params": {}})
    assert empty_patch.status_code == 422

    # DST nonexistent spring-forward asks clarification cleanly via API
    dst_r = client.post(
        "/api/v1/commands/interpret",
        json={"text": "2026-03-08 2:30 am doctor appointment add karo", "timezone": "America/New_York", "force_new_plan": True},
    )
    assert dst_r.status_code == 200
    assert dst_r.json()["outcome"] == "clarification_needed"
    assert len(dst_r.json()["plan"]["pending_clarifications"]) == 1

    # "8 not AM" resolves deterministically without clarification to 20:00 IST
    not_am = client.post(
        "/api/v1/commands/interpret",
        json={"text": "Tomorrow 8 not AM doctor appointment add karo", "timezone": "Asia/Kolkata", "force_new_plan": True},
    )
    assert not_am.status_code == 200
    assert not_am.json()["outcome"] == "plan_created"
    st = datetime.fromisoformat(not_am.json()["plan"]["actions"][0]["params"]["start_at_utc"]).astimezone(ZoneInfo("Asia/Kolkata"))
    assert st.hour == 20 and st.minute == 0

    # History clear preserves executed artifacts cleanly
    del_res = client.delete("/api/v1/history")
    assert del_res.status_code == 200
    assert del_res.json()["deleted_plans"] >= 1

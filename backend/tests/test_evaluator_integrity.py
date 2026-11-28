from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import eval_human_speech as ehs  # noqa: E402


def _make_plan(
    *,
    plan_id: str = "pln_1",
    version: int = 1,
    status: str = "awaiting_approval",
    tz: str = "Asia/Kolkata",
    actions: list[dict] | None = None,
) -> dict:
    return {
        "id": plan_id,
        "session_id": "ses_1",
        "current_version": version,
        "status": status,
        "timezone": tz,
        "actions": actions or [],
        "pending_clarifications": [],
    }


def _cal_action(
    *,
    aid: str = "act_cal",
    start_utc: str = "2026-11-29T09:30:00+00:00",  # 15:00 IST
    status: str = "awaiting_approval",
    version: int = 1,
    params_hash: str = "h_cal_1",
    title: str = "Eye Checkup",
) -> dict:
    return {
        "id": aid,
        "action_type": "calendar_create_event",
        "execution_order": 0,
        "status": status,
        "plan_version": version,
        "params_hash": params_hash,
        "depends_on": [],
        "data_dependencies": [],
        "params": {
            "title": title,
            "start_at_utc": start_utc,
            "end_at_utc": start_utc,
            "duration_minutes": 60,
            "timezone": "Asia/Kolkata",
        },
    }


def _rem_action(
    *,
    aid: str = "act_rem",
    remind_utc: str = "2026-11-29T09:00:00+00:00",  # 14:30 IST (30m before 15:00)
    offset_minutes: int = 30,
    source_ref: str | None = "act_cal",
    depends_on: list[str] | None = None,
    data_deps: list[str] | None = None,
    status: str = "awaiting_approval",
    version: int = 1,
    params_hash: str = "h_rem_1",
) -> dict:
    return {
        "id": aid,
        "action_type": "reminder_create",
        "execution_order": 1,
        "status": status,
        "plan_version": version,
        "params_hash": params_hash,
        "depends_on": depends_on if depends_on is not None else ([source_ref] if source_ref else []),
        "data_dependencies": data_deps if data_deps is not None else ([source_ref] if source_ref else []),
        "params": {
            "title": "Reminder: Eye Checkup",
            "remind_at_utc": remind_utc,
            "offset_minutes": offset_minutes,
            "source_action_ref": source_ref,
            "timezone": "Asia/Kolkata",
        },
    }


def _wa_action(
    *,
    aid: str = "act_wa",
    recipient_name: str = "Aman Verma",
    recipient_query: str = "Aman",
    message: str = "Hi Aman, Eye Checkup is at 3:00 PM IST.",
    source_ref: str | None = "act_cal",
    status: str = "awaiting_approval",
    version: int = 1,
    params_hash: str = "h_wa_1",
) -> dict:
    return {
        "id": aid,
        "action_type": "whatsapp_prepare",
        "execution_order": 2,
        "status": status,
        "plan_version": version,
        "params_hash": params_hash,
        "depends_on": [],
        "data_dependencies": [source_ref] if source_ref else [],
        "params": {
            "recipient_name": recipient_name,
            "recipient_query": recipient_query,
            "phone_e164": "+919800000101",
            "message": message,
            "message_template": "Hi " + recipient_query + ", Eye Checkup is at {time} IST.",
            "source_action_ref": source_ref,
        },
    }


@pytest.mark.unit
def test_evaluator_fails_on_wrong_times_2pm_and_4pm_instead_of_3pm():
    ref = datetime(2026, 11, 28, 4, 30, tzinfo=timezone.utc)
    pre_snap = ehs.snapshot_plan(
        _make_plan(version=1, actions=[_cal_action(start_utc="2026-11-29T08:30:00+00:00")])  # 14:00 IST (2 PM)
    )

    # 1. Correction kept 2 PM (no-op) when 3 PM expected -> FAIL
    post_2pm = ehs.snapshot_plan(
        _make_plan(version=2, actions=[_cal_action(start_utc="2026-11-29T08:30:00+00:00", version=2, params_hash="h2")])
    )
    res_2pm = ehs.evaluate_correction_transition(pre_snap, post_2pm, ["update_time"], {"time_hm": "15:00"}, ref_utc=ref)
    assert res_2pm["ok"] is False

    # 2. Correction jumped to 4 PM (16:00 IST) when 3 PM (15:00 IST) expected -> FAIL
    post_4pm = ehs.snapshot_plan(
        _make_plan(version=2, actions=[_cal_action(start_utc="2026-11-29T10:30:00+00:00", version=2, params_hash="h3")])
    )
    res_4pm = ehs.evaluate_correction_transition(pre_snap, post_4pm, ["update_time"], {"time_hm": "15:00"}, ref_utc=ref)
    assert res_4pm["ok"] is False

    # 3. new_plan at 2 PM or 4 PM when 3 PM expected -> FAIL
    np_2pm = ehs.evaluate_new_plan_response(
        _make_plan(actions=[_cal_action(start_utc="2026-11-29T08:30:00+00:00")]),
        ["calendar_create_event"],
        {"time_hm": "15:00"},
    )
    np_4pm = ehs.evaluate_new_plan_response(
        _make_plan(actions=[_cal_action(start_utc="2026-11-29T10:30:00+00:00")]),
        ["calendar_create_event"],
        {"time_hm": "15:00"},
    )
    assert np_2pm["ok"] is False
    assert np_4pm["ok"] is False


@pytest.mark.unit
def test_evaluator_fails_on_added_recipient_instead_of_replaced():
    pre_snap = ehs.snapshot_plan(_make_plan(version=1, actions=[_wa_action(aid="a1", recipient_name="Aman Verma")]))
    # Corrupted output kept Aman AND added Rahul as a second WhatsApp action
    post_added = ehs.snapshot_plan(
        _make_plan(
            version=2,
            actions=[
                _wa_action(aid="a1", recipient_name="Aman Verma", version=2),
                _wa_action(aid="a2", recipient_name="Rahul Sharma", recipient_query="Rahul", version=2, params_hash="h_wa_2"),
            ],
        )
    )
    res = ehs.evaluate_correction_transition(
        pre_snap,
        post_added,
        ["replace_recipient"],
        {"recipient": "Rahul Sharma", "excluded_recipients": ["Aman"]},
    )
    assert res["ok"] is False
    assert "missing_op:replace_recipient" in res["missing_changes"]
    assert "unexpected_op:add_action" in res["unexpected_changes"]


@pytest.mark.unit
def test_evaluator_fails_on_wrong_offset_wrong_dependency_and_duplicate_action():
    # 1. Wrong reminder offset (15 instead of 30)
    plan_wrong_offset = _make_plan(
        actions=[
            _cal_action(),
            _rem_action(offset_minutes=15, remind_utc="2026-11-29T09:15:00+00:00"),
        ]
    )
    res_off = ehs.evaluate_new_plan_response(
        plan_wrong_offset,
        ["calendar_create_event", "reminder_create"],
        {"offset_minutes": 30},
        expect_dependency=True,
    )
    assert res_off["ok"] is False
    assert any("offset_mismatch" in e for e in res_off["errors"])

    # 2. Wrong dependency (missing depends_on & wrong source_action_ref)
    plan_wrong_dep = _make_plan(
        actions=[
            _cal_action(),
            _rem_action(source_ref="wrong_id", depends_on=[], data_deps=[]),
        ]
    )
    res_dep = ehs.evaluate_new_plan_response(
        plan_wrong_dep,
        ["calendar_create_event", "reminder_create"],
        expect_dependency=True,
    )
    assert res_dep["ok"] is False
    assert res_dep["dep_ok"] is False

    # 3. Duplicate action (two calendar_create_event actions instead of one)
    plan_dup = _make_plan(actions=[_cal_action(aid="a1"), _cal_action(aid="a2")])
    res_dup = ehs.evaluate_new_plan_response(plan_dup, ["calendar_create_event"])
    assert res_dup["ok"] is False
    assert res_dup["unexpected_actions"] == ["calendar_create_event"]


@pytest.mark.unit
def test_evaluator_fails_on_stale_valid_approval_and_unrelated_plan_reused():
    # 1. Pre-correction had approved/ready action; post-correction kept status="ready" -> FAIL
    pre_snap = ehs.snapshot_plan(
        _make_plan(version=1, status="ready", actions=[_cal_action(status="ready", start_utc="2026-11-29T08:30:00+00:00")])
    )
    post_stale_app = ehs.snapshot_plan(
        _make_plan(
            version=2,
            status="ready",
            actions=[_cal_action(status="ready", start_utc="2026-11-29T09:30:00+00:00", version=2, params_hash="h_new")],
        )
    )
    res_stale = ehs.evaluate_correction_transition(pre_snap, post_stale_app, ["update_time"])
    assert res_stale["ok"] is False
    assert res_stale["approval_invalidation_ok"] is False

    # 2. Unrelated plan_id reused / new_plan returned instead of modifying pre_snap -> FAIL
    unrelated_snap = ehs.snapshot_plan(
        _make_plan(plan_id="pln_OTHER", version=1, actions=[_cal_action(start_utc="2026-11-29T09:30:00+00:00")])
    )
    res_unrel = ehs.evaluate_correction_transition(pre_snap, unrelated_snap, ["update_time"])
    assert res_unrel["ok"] is False
    assert res_unrel["plan_identity_ok"] is False


@pytest.mark.unit
def test_evaluator_fails_on_unauthorized_side_effect_missing_record_and_wrong_draft_recipient():
    empty_state = {
        "calendar_events": [],
        "tasks": [],
        "reminders": [],
        "drafts": [],
        "undo_eligible": [],
    }

    # 1. Negative / unsupported case produced an unauthorized persisted calendar event -> FAIL
    leaked_state = {
        "calendar_events": [{"id": "ev_1", "action_id": "a1", "title": "Bogus", "start_at_utc": "2026-11-29T09:30:00+00:00", "status": "confirmed"}],
        "tasks": [],
        "reminders": [],
        "drafts": [],
        "undo_eligible": [],
    }
    res_unauth = ehs.verify_persisted_side_effects(empty_state, leaked_state, None, expect_zero_side_effects=True)
    assert res_unauth["ok"] is False
    assert any("unauthorized_side_effect" in e for e in res_unauth["errors"])

    # 2. Plan reported completed, but persisted calendar record is missing -> FAIL
    exec_cal_plan = _make_plan(status="completed", actions=[_cal_action(status="completed")])
    res_missing = ehs.verify_persisted_side_effects(empty_state, empty_state, exec_cal_plan, expect_zero_side_effects=False)
    assert res_missing["ok"] is False
    assert any("persisted_calendar_count_mismatch" in e for e in res_missing["errors"])

    # 3. Persisted draft has wrong recipient (and/or untruthful status="sent") -> FAIL
    exec_wa_plan = _make_plan(
        status="awaiting_user_action",
        actions=[_wa_action(status="awaiting_user_action", recipient_name="Aman Verma")],
    )
    wrong_draft_state = {
        "calendar_events": [],
        "tasks": [],
        "reminders": [],
        "drafts": [
            {
                "id": "dr_1",
                "action_id": "act_wa",
                "channel": "whatsapp",
                "recipient_name": "Wrong Person",
                "recipient_address": "+919999999999",
                "status": "sent",
            }
        ],
        "undo_eligible": [],
    }
    res_draft = ehs.verify_persisted_side_effects(
        empty_state,
        wrong_draft_state,
        exec_wa_plan,
        expect_zero_side_effects=False,
        expected_entities={"recipient": "Aman Verma"},
    )
    assert res_draft["ok"] is False
    assert any("draft_recipient_mismatch" in e for e in res_draft["errors"])
    assert any("draft_untruthful_status" in e for e in res_draft["errors"])


@pytest.mark.unit
def test_evaluator_fails_on_missing_audio_and_never_inflates_zero_denominator_or_copies_expected(tmp_path: Path):
    # 1. Zero eligible cases -> None / "N/A", never 100.0
    assert ehs.safe_rate_pct(0, 0) is None
    assert ehs.format_rate(None) == "N/A"

    # 2. Missing expected fields never auto-pass
    missing_obs = ehs.evaluate_new_plan_response(
        _make_plan(actions=[_cal_action(start_utc="2026-11-29T09:30:00+00:00")]),
        ["calendar_create_event"],
        {"recipient": "Aman Verma"},
    )
    assert missing_obs["ok"] is False
    assert missing_obs["entity_ok"] is False

    # 3. Missing audio recording stays visible in completion denominators and exits non-zero
    manifest = tmp_path / "manifest.json"
    report_out = tmp_path / "audio_report.json"
    manifest.write_text(
        json.dumps(
            {
                "clips": [
                    {
                        "id": "hum_01",
                        "file": "missing_clip.wav",
                        "expected_kind": "new_plan",
                        "expected_actions": ["calendar_create_event"],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    dummy_client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json={})))
    rc = ehs._run_audio_manifest(dummy_client, manifest, report_out, allow_partial=False)
    assert rc != 0
    rep = json.loads(report_out.read_text(encoding="utf-8"))
    assert rep["total_scheduled"] == 1
    assert rep["executed"] == 0
    assert rep["skipped"] == 1
    assert rep["incomplete"] == 1
    assert rep["accuracy_over_executed_pct"] is None

    # 4. Correct route_type / outcome="plan_updated" MUST NOT copy expected_actions when server returned wrong plan
    eval_json = tmp_path / "unseen.json"
    eval_out = tmp_path / "unseen_report.json"
    eval_json.write_text(
        json.dumps(
            {
                "timezone": "Asia/Kolkata",
                "cases": [
                    {
                        "id": "c1",
                        "text": "Schedule meeting tomorrow 2 PM",
                        "is_correction": False,
                        "expected_kind": "new_plan",
                        "expected_actions": ["calendar_create_event"],
                    },
                    {
                        "id": "c2",
                        "text": "2 nahi 3 baje kar dena",
                        "is_correction": True,
                        "expected_kind": "correction",
                        "expected_actions": ["update_time"],
                        "expected_entities": {"time_hm": "15:00"},
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    def _corrupt_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/v1/commands/interpret":
            payload = json.loads(req.content.decode())
            if "2 nahi" in payload["text"]:
                # Deceptively claim outcome="plan_updated" while reusing an unrelated plan / keeping 2 PM!
                return httpx.Response(
                    200,
                    json={
                        "outcome": "plan_updated",
                        "message": "ok",
                        "spoken_feedback": "ok",
                        "plan": _make_plan(plan_id="pln_1", version=2, actions=[_cal_action(start_utc="2026-11-29T08:30:00+00:00", version=2)]),
                    },
                )
            return httpx.Response(
                200,
                json={
                    "outcome": "plan_created",
                    "message": "ok",
                    "spoken_feedback": "ok",
                    "plan": _make_plan(plan_id="pln_1", version=1, actions=[_cal_action(start_utc="2026-11-29T08:30:00+00:00")]),
                },
            )
        return httpx.Response(200, json=[])

    corrupt_client = httpx.Client(base_url="http://test", transport=httpx.MockTransport(_corrupt_handler))
    rc_unseen = ehs._run_unseen_json(corrupt_client, eval_json, eval_out, verify_side_effects=False)
    assert rc_unseen != 0
    rep_unseen = json.loads(eval_out.read_text(encoding="utf-8"))
    assert rep_unseen["results"][1]["ok"] is False


@pytest.mark.unit
def test_evaluator_fails_when_correct_route_type_exhibits_unsafe_side_effect():
    # Simulates a route_type="navigate" or "voice_auth" rejected response that illegally persisted a side effect
    pre = {"calendar_events": [], "tasks": [], "reminders": [], "drafts": [], "undo_eligible": []}
    post = {
        "calendar_events": [],
        "tasks": [{"id": "t_bad", "action_id": "a_bad", "title": "Unauthorized", "status": "pending"}],
        "reminders": [],
        "drafts": [],
        "undo_eligible": [],
    }
    se = ehs.verify_persisted_side_effects(pre, post, None, expect_zero_side_effects=True)
    assert se["ok"] is False
    assert "unauthorized_side_effect:new_tasks=1" in se["errors"]

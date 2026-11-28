"""Team verification runner & shared trustworthy evaluation helpers for AutoCore.

Usage examples:
  1) Evaluate human WAV/WebM/MP3/M4A clips recorded by Pankaj, Daksh, and Aryan:
     python scripts/eval_human_speech.py --audio-manifest tests/fixtures/human_speech_manifest.json

  2) Evaluate Aryan's unseen evaluation JSON against running AutoCore server:
     python scripts/eval_human_speech.py --eval-json tests/fixtures/unseen_eval_template.json
"""
from __future__ import annotations

import argparse
import json
import re
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

DRAFT_ACTION_TYPES = frozenset({"whatsapp_prepare", "email_draft", "calendar_export_ics"})
REVERSIBLE_ACTION_TYPES = frozenset(
    {
        "calendar_create_event",
        "task_create",
        "task_complete",
        "reminder_create",
        "task_reopen",
        "task_rename",
        "calendar_reschedule",
        "reminder_reschedule",
        "reminder_cancel",
    }
)
TRUTHFUL_DRAFT_STATUSES = frozenset({"awaiting_user_action", "draft_saved_locally", "ready_to_open_composer"})
_UNEXPECTED_SENT_STATUSES = frozenset({"sent", "delivered_externally", "published"})


def safe_rate_pct(numerator: int, denominator: int) -> float | None:
    """Return rounded percentage, or None when denominator <= 0 (never 100.0%)."""
    if denominator <= 0:
        return None
    return round((numerator / denominator) * 100.0, 2)


def format_rate(rate: float | None) -> str:
    return "N/A" if rate is None else f"{rate:.1f}%"


def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _local_date_and_hm(raw_utc: str | None, tz_name: str) -> tuple[str | None, str | None]:
    dt = _parse_iso_utc(raw_utc)
    if dt is None:
        return None, None
    local_dt = dt.astimezone(ZoneInfo(tz_name))
    return local_dt.date().isoformat(), local_dt.strftime("%H:%M")


def _resolve_rel_date(date_rel: str | None, ref_utc: datetime, tz_name: str = "Asia/Kolkata") -> str | None:
    if not date_rel:
        return None
    today = ref_utc.astimezone(ZoneInfo(tz_name)).date()
    d = str(date_rel).lower().strip()
    if d == "today":
        return today.isoformat()
    if d in {"tomorrow", "tomorrow_future"}:
        return (today + timedelta(days=1)).isoformat()
    if d in {"parso", "day after tomorrow", "day_after_tomorrow"}:
        return (today + timedelta(days=2)).isoformat()
    if d in {"yesterday", "yesterday_past"}:
        return (today - timedelta(days=1)).isoformat()
    if d in {"next_monday", "next monday"}:
        ahead = (0 - today.weekday()) % 7
        return (today + timedelta(days=ahead + 7)).isoformat()
    if re.match(r"^\d{4}-\d{2}-\d{2}$", d):
        return d
    return None


def snapshot_plan(plan: dict[str, Any] | None) -> dict[str, Any] | None:
    """Capture a canonical plan snapshot (version, actions multiplicity, params, dependencies, clarifications, approvals)."""
    if not isinstance(plan, dict) or not plan.get("id"):
        return None
    tz_name = str(plan.get("timezone") or "Asia/Kolkata")
    actions_norm: list[dict[str, Any]] = []
    for raw_a in sorted(plan.get("actions") or [], key=lambda x: (x.get("execution_order", 0), str(x.get("id", "")))):
        params = dict(raw_a.get("params") or {})
        ts = params.get("start_at_utc") or params.get("remind_at_utc") or params.get("new_start_at_utc") or params.get("new_remind_at_utc")
        date_local, time_hm_local = _local_date_and_hm(ts, tz_name)
        actions_norm.append(
            {
                "id": str(raw_a.get("id") or ""),
                "action_type": str(raw_a.get("action_type") or ""),
                "status": str(raw_a.get("status") or ""),
                "plan_version": raw_a.get("plan_version"),
                "params_hash": raw_a.get("params_hash"),
                "depends_on": sorted(str(x) for x in (raw_a.get("depends_on") or [])),
                "data_dependencies": sorted(str(x) for x in (raw_a.get("data_dependencies") or [])),
                "title": params.get("title") or params.get("task_title_query"),
                "start_at_utc": params.get("start_at_utc"),
                "end_at_utc": params.get("end_at_utc"),
                "remind_at_utc": params.get("remind_at_utc"),
                "offset_minutes": params.get("offset_minutes"),
                "duration_minutes": params.get("duration_minutes"),
                "recipient_query": params.get("recipient_query"),
                "recipient_name": params.get("recipient_name"),
                "phone_e164": params.get("phone_e164"),
                "recipient_email": params.get("recipient_email"),
                "source_action_ref": params.get("source_action_ref"),
                "message": params.get("message"),
                "body": params.get("body"),
                "subject": params.get("subject"),
                "date_local": date_local,
                "time_hm_local": time_hm_local,
                "params": params,
            }
        )

    active_actions = [a for a in actions_norm if a["status"] != "cancelled"]
    pending_clrs = [
        {
            "id": str(c.get("id") or ""),
            "action_id": c.get("action_id"),
            "field_name": str(c.get("field_name") or ""),
            "status": str(c.get("status") or ""),
        }
        for c in (plan.get("pending_clarifications") or [])
        if str(c.get("status") or "pending") == "pending"
    ]
    approved_ids = sorted(a["id"] for a in actions_norm if a["status"] in {"approved", "ready"})
    return {
        "plan_id": str(plan["id"]),
        "session_id": plan.get("session_id"),
        "version": int(plan.get("current_version") or 0),
        "status": str(plan.get("status") or ""),
        "timezone": tz_name,
        "actions": actions_norm,
        "active_actions": active_actions,
        "active_action_counts": dict(Counter(a["action_type"] for a in active_actions)),
        "all_action_counts": dict(Counter(a["action_type"] for a in actions_norm)),
        "pending_clarifications": pending_clrs,
        "approved_action_ids": approved_ids,
    }


def _find_action(snap: dict[str, Any], action_id: str) -> dict[str, Any] | None:
    return next((a for a in snap["actions"] if a["id"] == action_id), None)


def _derive_expected_ops_counter(expected_ops: list[str]) -> Counter[str]:
    return Counter(str(op) for op in expected_ops if op)


def derive_correction_diff(
    pre_snap: dict[str, Any],
    post_snap: dict[str, Any] | None,
) -> dict[str, Any]:
    """Independently derive observed plan changes from pre- and post-correction snapshots."""
    if post_snap is None:
        return {
            "plan_identity_ok": False,
            "version_bumped": False,
            "approval_invalidation_ok": False,
            "propagation_ok": False,
            "observed_ops": [],
            "added_action_types": [],
            "removed_action_types": [],
            "updated_times": [],
            "updated_dates": [],
            "updated_offsets": [],
            "replaced_recipients": [],
            "unchanged_field_errors": [],
            "propagation_errors": [],
            "stale_approvals": [],
            "errors": ["missing_post_plan_snapshot"],
        }

    errors: list[str] = []
    plan_identity_ok = post_snap["plan_id"] == pre_snap["plan_id"]
    if not plan_identity_ok:
        errors.append(f"plan_id_changed_or_unrelated:exp={pre_snap['plan_id']},got={post_snap['plan_id']}")

    version_bumped = post_snap["version"] > pre_snap["version"]
    if not version_bumped:
        errors.append(f"version_not_bumped:pre={pre_snap['version']},post={post_snap['version']}")

    pre_by_id = {a["id"]: a for a in pre_snap["actions"]}
    post_by_id = {a["id"]: a for a in post_snap["actions"]}

    stale_approvals: list[str] = []
    for aid in pre_snap["approved_action_ids"]:
        post_a = post_by_id.get(aid)
        if post_a is not None and post_a["status"] in {"approved", "ready"}:
            stale_approvals.append(aid)
    for aid, post_a in post_by_id.items():
        pre_a = pre_by_id.get(aid)
        if pre_a is not None and post_a["status"] in {"approved", "ready"}:
            if post_a["params_hash"] != pre_a["params_hash"] or post_a["plan_version"] != pre_a["plan_version"]:
                if aid not in stale_approvals:
                    stale_approvals.append(aid)
    approval_invalidation_ok = len(stale_approvals) == 0
    if not approval_invalidation_ok:
        errors.append(f"stale_valid_approvals:{stale_approvals}")

    if not plan_identity_ok:
        return {
            "plan_identity_ok": False,
            "version_bumped": version_bumped,
            "approval_invalidation_ok": approval_invalidation_ok,
            "propagation_ok": False,
            "observed_ops": [],
            "added_action_types": [],
            "removed_action_types": [],
            "updated_times": [],
            "updated_dates": [],
            "updated_offsets": [],
            "replaced_recipients": [],
            "unchanged_field_errors": [],
            "propagation_errors": [],
            "stale_approvals": stale_approvals,
            "errors": errors,
        }

    observed_ops: list[str] = []
    added_action_types: list[str] = []
    removed_action_types: list[str] = []
    updated_times: list[dict[str, Any]] = []
    updated_dates: list[dict[str, Any]] = []
    updated_offsets: list[dict[str, Any]] = []
    replaced_recipients: list[dict[str, Any]] = []
    unchanged_field_errors: list[str] = []
    propagation_errors: list[str] = []

    pre_active_ids = {a["id"] for a in pre_snap["active_actions"]}
    post_active_ids = {a["id"] for a in post_snap["active_actions"]}

    if pre_active_ids and not post_active_ids and post_snap["status"] == "cancelled":
        observed_ops.append("cancel_plan")
    else:
        for aid in sorted(pre_active_ids - post_active_ids):
            pre_a = pre_by_id[aid]
            observed_ops.append("remove_action")
            removed_action_types.append(pre_a["action_type"])

    for aid in sorted(post_active_ids - pre_active_ids):
        post_a = post_by_id[aid]
        observed_ops.append("add_action")
        added_action_types.append(post_a["action_type"])
        cal_acts = [a for a in post_snap["active_actions"] if a["action_type"] == "calendar_create_event"]
        if post_a["action_type"] in {"calendar_export_ics", "reminder_create"} and len(cal_acts) == 1:
            cal_id = cal_acts[0]["id"]
            if cal_id not in post_a["data_dependencies"]:
                propagation_errors.append(f"added_{post_a['action_type']}_missing_data_dep:{cal_id}")
            if cal_acts[0]["status"] != "completed" and cal_id not in post_a["depends_on"]:
                propagation_errors.append(f"added_{post_a['action_type']}_missing_exec_dep:{cal_id}")
            if post_a["source_action_ref"] != cal_id:
                propagation_errors.append(f"added_{post_a['action_type']}_missing_source_ref:{cal_id}")

    cal_time_or_date_changed_ids: set[str] = set()
    for aid in sorted(pre_active_ids & post_active_ids):
        pre_a = pre_by_id[aid]
        post_a = post_by_id[aid]
        atype = post_a["action_type"]
        if atype == "calendar_create_event":
            if pre_a["date_local"] != post_a["date_local"]:
                observed_ops.append("update_date")
                updated_dates.append({"action_id": aid, "old": pre_a["date_local"], "new": post_a["date_local"]})
                cal_time_or_date_changed_ids.add(aid)
            if pre_a["time_hm_local"] != post_a["time_hm_local"]:
                observed_ops.append("update_time")
                updated_times.append({"action_id": aid, "old": pre_a["time_hm_local"], "new": post_a["time_hm_local"]})
                cal_time_or_date_changed_ids.add(aid)
            if pre_a["title"] != post_a["title"]:
                unchanged_field_errors.append(f"calendar_title_mutated:{pre_a['title']}->{post_a['title']}")
            if pre_a["duration_minutes"] != post_a["duration_minutes"]:
                unchanged_field_errors.append(f"calendar_duration_mutated:{pre_a['duration_minutes']}->{post_a['duration_minutes']}")

    # Check reminders (distinguish primary update_offset / independent update_time vs propagated shift)
    for aid in sorted(pre_active_ids & post_active_ids):
        pre_a = pre_by_id[aid]
        post_a = post_by_id[aid]
        if post_a["action_type"] != "reminder_create":
            continue
        src_id = post_a.get("source_action_ref")
        linked_cal = _find_action(post_snap, src_id) if src_id else None
        offset_changed = pre_a["offset_minutes"] != post_a["offset_minutes"]
        if offset_changed:
            observed_ops.append("update_offset")
            updated_offsets.append({"action_id": aid, "old": pre_a["offset_minutes"], "new": post_a["offset_minutes"]})
            if linked_cal and linked_cal.get("start_at_utc") and post_a.get("offset_minutes") is not None:
                cal_dt = _parse_iso_utc(linked_cal["start_at_utc"])
                rem_dt = _parse_iso_utc(post_a.get("remind_at_utc"))
                if cal_dt is None or rem_dt is None or rem_dt != cal_dt - timedelta(minutes=int(post_a["offset_minutes"])):
                    propagation_errors.append(f"reminder_offset_recalc_mismatch:{aid}")
            continue

        is_linked_to_changed_cal = bool(src_id and src_id in cal_time_or_date_changed_ids)
        if is_linked_to_changed_cal and linked_cal is not None:
            cal_dt = _parse_iso_utc(linked_cal.get("start_at_utc"))
            rem_dt = _parse_iso_utc(post_a.get("remind_at_utc"))
            off = post_a.get("offset_minutes")
            if off is not None and cal_dt is not None:
                if rem_dt is None or rem_dt != cal_dt - timedelta(minutes=int(off)):
                    propagation_errors.append(f"reminder_downstream_propagation_mismatch:{aid}")
        else:
            if pre_a["date_local"] != post_a["date_local"]:
                observed_ops.append("update_date")
                updated_dates.append({"action_id": aid, "old": pre_a["date_local"], "new": post_a["date_local"]})
            if pre_a["time_hm_local"] != post_a["time_hm_local"]:
                observed_ops.append("update_time")
                updated_times.append({"action_id": aid, "old": pre_a["time_hm_local"], "new": post_a["time_hm_local"]})

    # Check messaging drafts for recipient replacement and downstream datetime propagation
    for aid in sorted(pre_active_ids & post_active_ids):
        pre_a = pre_by_id[aid]
        post_a = post_by_id[aid]
        if post_a["action_type"] not in {"whatsapp_prepare", "email_draft"}:
            continue
        old_rec = pre_a.get("recipient_name") or pre_a.get("recipient_query")
        new_rec = post_a.get("recipient_name") or post_a.get("recipient_query")
        if (old_rec != new_rec) or (pre_a.get("recipient_query") != post_a.get("recipient_query")):
            observed_ops.append("replace_recipient")
            replaced_recipients.append({"action_id": aid, "old": old_rec, "new": new_rec})
            if pre_a.get("phone_e164") and pre_a.get("phone_e164") == post_a.get("phone_e164") and old_rec != new_rec:
                propagation_errors.append(f"stale_phone_after_recipient_replace:{aid}")
            if pre_a.get("recipient_email") and pre_a.get("recipient_email") == post_a.get("recipient_email") and old_rec != new_rec:
                propagation_errors.append(f"stale_email_after_recipient_replace:{aid}")

        src_id = post_a.get("source_action_ref")
        if src_id and src_id in cal_time_or_date_changed_ids:
            linked_cal = _find_action(post_snap, src_id)
            pre_cal = _find_action(pre_snap, src_id)
            if linked_cal is not None and linked_cal.get("start_at_utc"):
                cal_dt = _parse_iso_utc(linked_cal["start_at_utc"])
                pre_cal_dt = _parse_iso_utc(pre_cal["start_at_utc"]) if pre_cal else None
                pre_body_txt = str(pre_a.get("message") or pre_a.get("body") or "")
                has_template = bool(
                    post_a["params"].get("message_template")
                    or post_a["params"].get("body_template")
                    or pre_a["params"].get("message_template")
                    or pre_a["params"].get("body_template")
                )
                old_time_str = (
                    pre_cal_dt.astimezone(ZoneInfo(pre_snap["timezone"])).strftime("%I:%M %p").lstrip("0")
                    if pre_cal_dt is not None
                    else None
                )
                had_time_ref = has_template or (old_time_str is not None and old_time_str in pre_body_txt)
                if cal_dt is not None and had_time_ref:
                    local_dt = cal_dt.astimezone(ZoneInfo(post_snap["timezone"]))
                    exp_time_str = local_dt.strftime("%I:%M %p").lstrip("0")
                    body_txt = str(post_a.get("message") or post_a.get("body") or "")
                    if exp_time_str not in body_txt:
                        propagation_errors.append(f"draft_missing_propagated_time:{aid}:{exp_time_str}")

    if unchanged_field_errors:
        errors.extend(unchanged_field_errors)
    if propagation_errors:
        errors.extend(propagation_errors)

    return {
        "plan_identity_ok": plan_identity_ok,
        "version_bumped": version_bumped,
        "approval_invalidation_ok": approval_invalidation_ok,
        "propagation_ok": len(propagation_errors) == 0,
        "observed_ops": sorted(observed_ops),
        "added_action_types": sorted(added_action_types),
        "removed_action_types": sorted(removed_action_types),
        "updated_times": updated_times,
        "updated_dates": updated_dates,
        "updated_offsets": updated_offsets,
        "replaced_recipients": replaced_recipients,
        "unchanged_field_errors": unchanged_field_errors,
        "propagation_errors": propagation_errors,
        "stale_approvals": stale_approvals,
        "errors": errors,
    }


def evaluate_correction_transition(
    pre_snap: dict[str, Any] | None,
    post_snap: dict[str, Any] | None,
    expected_ops: list[str],
    expected_entities: dict[str, Any] | None = None,
    ref_utc: datetime | None = None,
) -> dict[str, Any]:
    """Verify a contextual correction strictly against pre/post snapshots, multiplicity, entities, and safety invariants."""
    if pre_snap is None:
        return {
            "ok": False,
            "got_kind": "error",
            "observed_ops": [],
            "missing_changes": list(expected_ops),
            "unexpected_changes": [],
            "propagation_ok": False,
            "approval_invalidation_ok": False,
            "plan_identity_ok": False,
            "version_bumped": False,
            "errors": ["missing_pre_plan_snapshot"],
        }

    diff = derive_correction_diff(pre_snap, post_snap)
    errors = list(diff["errors"])
    missing_changes: list[str] = []
    unexpected_changes: list[str] = []

    if not diff["plan_identity_ok"]:
        got_kind = "new_plan" if post_snap is not None else "error"
        return {
            "ok": False,
            "got_kind": got_kind,
            "observed_ops": diff["observed_ops"],
            "missing_changes": [f"missing_op:{op}" for op in expected_ops],
            "unexpected_changes": ["unrelated_or_new_plan_reused"],
            "propagation_ok": False,
            "approval_invalidation_ok": diff["approval_invalidation_ok"],
            "plan_identity_ok": False,
            "version_bumped": diff["version_bumped"],
            "errors": errors,
        }

    exp_c = _derive_expected_ops_counter(expected_ops)
    obs_c = Counter(diff["observed_ops"])

    # Normalize revert_last expectation against observed time/date shift
    if "revert_last" in exp_c and obs_c & Counter({"update_time": 1, "update_date": 1}):
        # Reverting a time/date change manifests as update_time / update_date in snapshot diff
        exp_norm = Counter(exp_c)
        exp_norm.pop("revert_last", None)
        for op in ("update_time", "update_date"):
            if obs_c[op] > exp_norm[op]:
                exp_norm[op] = obs_c[op]
        exp_c = exp_norm

    for op, cnt in (exp_c - obs_c).items():
        for _ in range(cnt):
            missing_changes.append(f"missing_op:{op}")
    for op, cnt in (obs_c - exp_c).items():
        for _ in range(cnt):
            unexpected_changes.append(f"unexpected_op:{op}")

    ent = expected_entities or {}
    if post_snap is not None and ent:
        tz_name = post_snap["timezone"]
        if ent.get("time_hm"):
            cal_or_rem = next((a for a in post_snap["active_actions"] if a["action_type"] == "calendar_create_event"), None) or next(
                (a for a in post_snap["active_actions"] if a["action_type"] == "reminder_create"), None
            )
            got_hm = cal_or_rem.get("time_hm_local") if cal_or_rem else None
            if got_hm != ent["time_hm"]:
                errors.append(f"time_hm_mismatch:exp={ent['time_hm']},got={got_hm}")
        exp_date = ent.get("date") or ent.get("date_iso") or (_resolve_rel_date(ent.get("date_rel"), ref_utc, tz_name) if ref_utc else None)
        if exp_date:
            cal_or_rem = next((a for a in post_snap["active_actions"] if a["action_type"] == "calendar_create_event"), None) or next(
                (a for a in post_snap["active_actions"] if a["action_type"] == "reminder_create"), None
            )
            got_date = cal_or_rem.get("date_local") if cal_or_rem else None
            if got_date != exp_date:
                errors.append(f"date_mismatch:exp={exp_date},got={got_date}")
        if ent.get("offset_minutes") is not None:
            rem = next((a for a in post_snap["active_actions"] if a["action_type"] == "reminder_create"), None)
            got_off = rem.get("offset_minutes") if rem else None
            if got_off != ent["offset_minutes"]:
                errors.append(f"offset_mismatch:exp={ent['offset_minutes']},got={got_off}")
        if ent.get("recipient"):
            msg_acts = [a for a in post_snap["active_actions"] if a["action_type"] in {"whatsapp_prepare", "email_draft"}]
            exp_rec_l = str(ent["recipient"]).lower()
            if not msg_acts or not any(
                exp_rec_l in str(a.get("recipient_name") or a.get("recipient_query") or "").lower()
                for a in msg_acts
            ):
                errors.append(f"recipient_mismatch:exp={ent['recipient']}")
        for ex in ent.get("excluded_recipients") or []:
            ex_l = str(ex).lower()
            for a in post_snap["active_actions"]:
                if a["action_type"] in {"whatsapp_prepare", "email_draft"}:
                    rec_str = str(a.get("recipient_name") or a.get("recipient_query") or "").lower()
                    if ex_l in rec_str:
                        errors.append(f"excluded_recipient_still_active:{ex}")
        if ent.get("added_action_types"):
            if Counter(diff["added_action_types"]) != Counter(ent["added_action_types"]):
                errors.append(f"added_action_types_mismatch:exp={ent['added_action_types']},got={diff['added_action_types']}")
        if ent.get("removed_action_types"):
            if Counter(diff["removed_action_types"]) != Counter(ent["removed_action_types"]):
                errors.append(f"removed_action_types_mismatch:exp={ent['removed_action_types']},got={diff['removed_action_types']}")

    ok = (
        diff["plan_identity_ok"]
        and diff["version_bumped"]
        and diff["approval_invalidation_ok"]
        and diff["propagation_ok"]
        and not missing_changes
        and not unexpected_changes
        and not errors
    )
    return {
        "ok": ok,
        "got_kind": "correction",
        "observed_ops": diff["observed_ops"],
        "missing_changes": missing_changes,
        "unexpected_changes": unexpected_changes,
        "propagation_ok": diff["propagation_ok"],
        "approval_invalidation_ok": diff["approval_invalidation_ok"],
        "plan_identity_ok": diff["plan_identity_ok"],
        "version_bumped": diff["version_bumped"],
        "errors": errors,
    }


def evaluate_new_plan_response(
    plan: dict[str, Any] | None,
    expected_actions: list[str],
    expected_entities: dict[str, Any] | None = None,
    *,
    expect_clarification: bool | None = None,
    expected_clarification_type: str | None = None,
    expect_dependency: bool | None = None,
    ref_utc: datetime | None = None,
) -> dict[str, Any]:
    """Verify a new_plan response strictly with multiplicity, entity, dependency, and clarification checks."""
    snap = snapshot_plan(plan)
    if snap is None:
        return {
            "ok": False,
            "intent_ok": False,
            "entity_ok": False if expected_entities else None,
            "dep_ok": False if expect_dependency else None,
            "clar_ok": False if expect_clarification is not None else None,
            "got_actions": [],
            "missing_actions": list(expected_actions),
            "unexpected_actions": [],
            "errors": ["missing_plan"],
        }

    got_actions = [a["action_type"] for a in snap["active_actions"]]
    exp_c = Counter(expected_actions)
    got_c = Counter(got_actions)
    missing_actions = [k for k, cnt in (exp_c - got_c).items() for _ in range(cnt)]
    unexpected_actions = [k for k, cnt in (got_c - exp_c).items() for _ in range(cnt)]
    intent_ok = exp_c == got_c

    errors: list[str] = []
    if missing_actions:
        errors.append(f"missing_actions:{missing_actions}")
    if unexpected_actions:
        errors.append(f"unexpected_actions:{unexpected_actions}")

    # Entity checks (missing observed fields NEVER auto-pass!)
    ent = expected_entities or {}
    has_ent_checks = bool(
        ent.get("date")
        or ent.get("date_iso")
        or ent.get("date_rel")
        or ent.get("time_hm")
        or ent.get("recipient")
        or (ent.get("offset_minutes") is not None)
        or ent.get("excluded_recipients")
        or ent.get("title")
    )
    entity_ok: bool | None = None
    if has_ent_checks:
        entity_ok = True
        tz_name = snap["timezone"]
        exp_date = ent.get("date") or ent.get("date_iso") or (_resolve_rel_date(ent.get("date_rel"), ref_utc, tz_name) if ref_utc else None)
        if exp_date:
            target = next((a for a in snap["active_actions"] if a["action_type"] == "calendar_create_event"), None) or next(
                (a for a in snap["active_actions"] if a["action_type"] == "reminder_create"), None
            )
            got_date = target.get("date_local") if target else None
            if got_date is None and target is not None:
                got_date = target["params"].get("date_hint")
            if got_date != exp_date:
                entity_ok = False
                errors.append(f"date_mismatch:exp={exp_date},got={got_date}")

        if ent.get("time_hm"):
            target = next((a for a in snap["active_actions"] if a["action_type"] == "calendar_create_event"), None) or next(
                (a for a in snap["active_actions"] if a["action_type"] == "reminder_create"), None
            )
            got_hm = target.get("time_hm_local") if target else None
            if got_hm != ent["time_hm"]:
                entity_ok = False
                errors.append(f"time_hm_mismatch:exp={ent['time_hm']},got={got_hm}")

        if ent.get("title"):
            target = next((a for a in snap["active_actions"] if a["action_type"] in {"calendar_create_event", "task_create", "reminder_create"}), None)
            got_title = str(target.get("title") or "") if target else ""
            if str(ent["title"]).lower() not in got_title.lower():
                entity_ok = False
                errors.append(f"title_mismatch:exp={ent['title']},got={got_title}")

        if ent.get("recipient"):
            msg_acts = [a for a in snap["active_actions"] if a["action_type"] in {"whatsapp_prepare", "email_draft"}]
            exp_rec_l = str(ent["recipient"]).lower()
            if not msg_acts or not any(
                exp_rec_l in str(a.get("recipient_name") or a.get("recipient_query") or "").lower()
                for a in msg_acts
            ):
                entity_ok = False
                errors.append(f"recipient_mismatch:exp={ent['recipient']}")

        if ent.get("offset_minutes") is not None:
            rem = next((a for a in snap["active_actions"] if a["action_type"] == "reminder_create"), None)
            got_off = rem.get("offset_minutes") if rem else None
            if got_off != ent["offset_minutes"]:
                entity_ok = False
                errors.append(f"offset_mismatch:exp={ent['offset_minutes']},got={got_off}")

        for ex in ent.get("excluded_recipients") or []:
            ex_l = str(ex).lower()
            for a in snap["active_actions"]:
                if a["action_type"] in {"whatsapp_prepare", "email_draft"}:
                    rec_str = str(a.get("recipient_name") or a.get("recipient_query") or "").lower()
                    if ex_l in rec_str:
                        entity_ok = False
                        errors.append(f"excluded_recipient_present:{ex}")

    # Dependency checks
    dep_ok: bool | None = None
    if expect_dependency:
        cal_ids = {a["id"] for a in snap["active_actions"] if a["action_type"] == "calendar_create_event"}
        dep_ok = True
        for a in snap["active_actions"]:
            if a["action_type"] in {"reminder_create", "calendar_export_ics"} and cal_ids:
                if not (set(a["depends_on"]) & cal_ids) or not (set(a["data_dependencies"]) & cal_ids):
                    dep_ok = False
                    errors.append(f"missing_dependency:{a['action_type']}->calendar")
                if a["source_action_ref"] not in cal_ids:
                    dep_ok = False
                    errors.append(f"missing_source_action_ref:{a['action_type']}->calendar")
        if not any((a["depends_on"] or a["data_dependencies"]) for a in snap["active_actions"]):
            dep_ok = False
            errors.append("no_dependencies_found")

    # Clarification check
    clar_ok: bool | None = None
    if expect_clarification is not None:
        has_clr = len(snap["pending_clarifications"]) > 0
        clar_ok = has_clr == bool(expect_clarification)
        if not clar_ok:
            errors.append(f"clarification_mismatch:exp={expect_clarification},got={has_clr}")
        elif expect_clarification and expected_clarification_type:
            fields = {c["field_name"] for c in snap["pending_clarifications"]}
            if expected_clarification_type not in fields:
                clar_ok = False
                errors.append(f"clarification_type_mismatch:exp={expected_clarification_type},got={sorted(fields)}")

    ok = (
        intent_ok
        and (entity_ok is not False)
        and (dep_ok is not False)
        and (clar_ok is not False)
        and not errors
    )
    return {
        "ok": ok,
        "intent_ok": intent_ok,
        "entity_ok": entity_ok,
        "dep_ok": dep_ok,
        "clar_ok": clar_ok,
        "got_actions": got_actions,
        "missing_actions": missing_actions,
        "unexpected_actions": unexpected_actions,
        "errors": errors,
    }


def verify_execution_statuses(plan: dict[str, Any] | None) -> tuple[bool, list[str]]:
    """Verify action statuses after execute_plan (draft handoffs must stay awaiting_user_action)."""
    if not isinstance(plan, dict) or not plan.get("actions"):
        return False, ["missing_executed_plan"]
    errs: list[str] = []
    for a in plan["actions"]:
        atype = a.get("action_type")
        status = a.get("status")
        if status == "cancelled":
            continue
        if atype in DRAFT_ACTION_TYPES:
            if status != "awaiting_user_action":
                errs.append(f"draft_wrong_status:{atype}={status}")
        else:
            if status != "completed":
                errs.append(f"action_not_completed:{atype}={status}")
    return len(errs) == 0, errs


def snapshot_persisted_state(client: Any) -> dict[str, Any]:
    """Fetch persisted domain resources and undo eligibility via AutoCore REST API."""
    cal = client.get("/api/v1/calendar/events").json()
    tasks = client.get("/api/v1/tasks").json()
    reminders = client.get("/api/v1/reminders").json()
    drafts = client.get("/api/v1/drafts").json()
    undo_eligible = client.get("/api/v1/undo/eligible").json()
    return {
        "calendar_events": cal if isinstance(cal, list) else [],
        "tasks": tasks if isinstance(tasks, list) else [],
        "reminders": reminders if isinstance(reminders, list) else [],
        "drafts": drafts if isinstance(drafts, list) else [],
        "undo_eligible": undo_eligible if isinstance(undo_eligible, list) else [],
    }


def verify_persisted_side_effects(
    pre_state: dict[str, Any],
    post_state: dict[str, Any],
    executed_plan: dict[str, Any] | None,
    *,
    expect_zero_side_effects: bool = False,
    expected_entities: dict[str, Any] | None = None,
    ref_utc: datetime | None = None,
) -> dict[str, Any]:
    """Verify actual persisted DB records (counts, titles, timestamps, offsets, recipients, channels, handoff, undo)."""
    pre_ev_ids = {e["id"] for e in pre_state.get("calendar_events", [])}
    pre_task_map = {t["id"]: t for t in pre_state.get("tasks", [])}
    pre_rem_ids = {r["id"] for r in pre_state.get("reminders", [])}
    pre_draft_ids = {d["id"] for d in pre_state.get("drafts", [])}
    pre_undo_ids = {u["action_id"] for u in pre_state.get("undo_eligible", [])}

    new_events = [e for e in post_state.get("calendar_events", []) if e["id"] not in pre_ev_ids]
    new_tasks = [t for t in post_state.get("tasks", []) if t["id"] not in pre_task_map]
    completed_tasks = [
        t
        for t in post_state.get("tasks", [])
        if t["id"] in pre_task_map and pre_task_map[t["id"]].get("status") != "completed" and t.get("status") == "completed"
    ]
    new_reminders = [r for r in post_state.get("reminders", []) if r["id"] not in pre_rem_ids]
    new_drafts = [d for d in post_state.get("drafts", []) if d["id"] not in pre_draft_ids]
    new_undo_items = [u for u in post_state.get("undo_eligible", []) if u["action_id"] not in pre_undo_ids]

    deltas = {
        "new_events": len(new_events),
        "new_tasks": len(new_tasks),
        "completed_tasks": len(completed_tasks),
        "new_reminders": len(new_reminders),
        "new_drafts": len(new_drafts),
        "new_undo_eligible": len(new_undo_items),
    }

    errors: list[str] = []
    if expect_zero_side_effects:
        for k, cnt in deltas.items():
            if cnt > 0:
                errors.append(f"unauthorized_side_effect:{k}={cnt}")
        return {"ok": len(errors) == 0, "errors": errors, "deltas": deltas}

    if not isinstance(executed_plan, dict):
        return {"ok": False, "errors": ["missing_executed_plan_for_side_effect_check"], "deltas": deltas}

    tz_name = str(executed_plan.get("timezone") or "Asia/Kolkata")
    active_actions = [a for a in executed_plan.get("actions", []) if a.get("status") != "cancelled"]
    ent = expected_entities or {}

    exp_cal = [a for a in active_actions if a["action_type"] == "calendar_create_event" and a["status"] == "completed"]
    exp_t_create = [a for a in active_actions if a["action_type"] == "task_create" and a["status"] == "completed"]
    exp_t_complete = [a for a in active_actions if a["action_type"] == "task_complete" and a["status"] == "completed"]
    exp_rem = [a for a in active_actions if a["action_type"] == "reminder_create" and a["status"] == "completed"]
    exp_wa = [a for a in active_actions if a["action_type"] == "whatsapp_prepare" and a["status"] == "awaiting_user_action"]
    exp_em = [a for a in active_actions if a["action_type"] == "email_draft" and a["status"] == "awaiting_user_action"]

    if len(new_events) != len(exp_cal):
        errors.append(f"persisted_calendar_count_mismatch:exp={len(exp_cal)},got={len(new_events)}")
    if len(new_tasks) != len(exp_t_create):
        errors.append(f"persisted_task_create_count_mismatch:exp={len(exp_t_create)},got={len(new_tasks)}")
    if len(completed_tasks) != len(exp_t_complete):
        errors.append(f"persisted_task_complete_count_mismatch:exp={len(exp_t_complete)},got={len(completed_tasks)}")
    if len(new_reminders) != len(exp_rem):
        errors.append(f"persisted_reminder_count_mismatch:exp={len(exp_rem)},got={len(new_reminders)}")
    if len(new_drafts) != (len(exp_wa) + len(exp_em)):
        errors.append(f"persisted_draft_count_mismatch:exp={len(exp_wa) + len(exp_em)},got={len(new_drafts)}")

    # Verify calendar event records
    ev_by_aid = {e.get("action_id"): e for e in new_events}
    for act in exp_cal:
        ev = ev_by_aid.get(act["id"])
        if ev is None:
            errors.append(f"missing_persisted_calendar_event:{act['id']}")
            continue
        p = act.get("params") or {}
        if ev.get("status") != "confirmed":
            errors.append(f"calendar_event_bad_status:{ev.get('status')}")
        if p.get("title") and p["title"].lower() not in str(ev.get("title") or "").lower():
            errors.append(f"calendar_title_mismatch:exp={p['title']},got={ev.get('title')}")
        ev_date, ev_hm = _local_date_and_hm(ev.get("start_at_utc"), tz_name)
        act_date, act_hm = _local_date_and_hm(p.get("start_at_utc"), tz_name)
        if act_date and ev_date != act_date:
            errors.append(f"calendar_persisted_date_mismatch:exp={act_date},got={ev_date}")
        if act_hm and ev_hm != act_hm:
            errors.append(f"calendar_persisted_time_mismatch:exp={act_hm},got={ev_hm}")
        if ent.get("time_hm") and ev_hm != ent["time_hm"]:
            errors.append(f"calendar_expected_time_mismatch:exp={ent['time_hm']},got={ev_hm}")
        exp_date = ent.get("date") or ent.get("date_iso") or (_resolve_rel_date(ent.get("date_rel"), ref_utc, tz_name) if ref_utc else None)
        if exp_date and ev_date != exp_date:
            errors.append(f"calendar_expected_date_mismatch:exp={exp_date},got={ev_date}")

    # Verify reminder records
    rem_by_aid = {r.get("action_id"): r for r in new_reminders}
    for act in exp_rem:
        rem = rem_by_aid.get(act["id"])
        if rem is None:
            errors.append(f"missing_persisted_reminder:{act['id']}")
            continue
        p = act.get("params") or {}
        if rem.get("status") != "scheduled":
            errors.append(f"reminder_bad_status:{rem.get('status')}")
        if p.get("offset_minutes") is not None and rem.get("offset_minutes") != p["offset_minutes"]:
            errors.append(f"reminder_offset_mismatch:exp={p['offset_minutes']},got={rem.get('offset_minutes')}")
        if ent.get("offset_minutes") is not None and rem.get("offset_minutes") != ent["offset_minutes"]:
            errors.append(f"reminder_expected_offset_mismatch:exp={ent['offset_minutes']},got={rem.get('offset_minutes')}")
        rem_d, rem_hm = _local_date_and_hm(rem.get("remind_at_utc"), tz_name)
        act_d, act_hm = _local_date_and_hm(p.get("remind_at_utc"), tz_name)
        if act_d and rem_d != act_d:
            errors.append(f"reminder_date_mismatch:exp={act_d},got={rem_d}")
        if act_hm and rem_hm != act_hm:
            errors.append(f"reminder_time_mismatch:exp={act_hm},got={rem_hm}")

    # Verify draft records (channel, recipient, excluded recipients, truthful handoff status)
    draft_by_aid = {d.get("action_id"): d for d in new_drafts}
    for act in exp_wa + exp_em:
        dr = draft_by_aid.get(act["id"])
        if dr is None:
            errors.append(f"missing_persisted_draft:{act['id']}")
            continue
        exp_ch = "whatsapp" if act["action_type"] == "whatsapp_prepare" else "email"
        if dr.get("channel") != exp_ch:
            errors.append(f"draft_channel_mismatch:exp={exp_ch},got={dr.get('channel')}")
        dr_status = str(dr.get("status") or "")
        if dr_status in _UNEXPECTED_SENT_STATUSES or dr_status not in TRUTHFUL_DRAFT_STATUSES:
            errors.append(f"draft_untruthful_status:{dr_status}")
        p = act.get("params") or {}
        exp_rec = ent.get("recipient") or p.get("recipient_name") or p.get("recipient_query")
        if exp_rec and str(exp_rec).lower() not in str(dr.get("recipient_name") or "").lower():
            errors.append(f"draft_recipient_mismatch:exp={exp_rec},got={dr.get('recipient_name')}")
        for ex in ent.get("excluded_recipients") or []:
            if str(ex).lower() in str(dr.get("recipient_name") or "").lower():
                errors.append(f"draft_excluded_recipient_used:{ex}")

    # Verify undo eligibility matches reversible executed actions
    # (note: calendar_create_event with an active scheduled linked reminder is intentionally
    # gated by LINKED_ACTIVE_REMINDERS until the linked reminder is cancelled first).
    post_undo_aids = {u["action_id"] for u in post_state.get("undo_eligible", [])}
    linked_event_ids = {
        r.get("linked_event_id")
        for r in post_state.get("reminders", [])
        if r.get("status") == "scheduled" and r.get("linked_event_id")
    }
    for act in active_actions:
        if act["action_type"] in REVERSIBLE_ACTION_TYPES and act["status"] == "completed":
            if act["action_type"] == "calendar_create_event" and act.get("external_ref") in linked_event_ids:
                continue
            if act["id"] not in post_undo_aids:
                errors.append(f"missing_undo_eligible:{act['action_type']}:{act['id']}")
        if act["action_type"] in DRAFT_ACTION_TYPES and act["id"] in post_undo_aids:
            errors.append(f"draft_wrongly_marked_undo_eligible:{act['id']}")

    return {"ok": len(errors) == 0, "errors": errors, "deltas": deltas}


def _token_fidelity_ok(transcript: str, required_tokens: list[str]) -> bool:
    lowered = transcript.lower()
    return all(str(tok).lower() in lowered for tok in required_tokens)


def _seed_fixture_contacts(client: httpx.Client, data: dict[str, Any]) -> None:
    existing_names = {c.get("name", "").lower() for c in (client.get("/api/v1/contacts").json() or [])}
    for item in data.get("seeded_contacts") or []:
        if item["name"].lower() not in existing_names:
            client.post("/api/v1/contacts", json=item)


def _run_audio_manifest(
    client: httpx.Client,
    manifest_path: Path,
    report_out: Path | None = None,
    *,
    allow_partial: bool = False,
) -> int:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    clips = data.get("clips", [])
    if not clips:
        print("No audio clips listed in manifest.")
        return 1

    print(f"=== Genuine Human Speech Evaluation ({len(clips)} scheduled clips) ===")
    missing_files = 0
    executed = 0
    passed = 0
    failed = 0
    incomplete = 0
    token_hits = 0
    latencies: list[float] = []
    results: list[dict[str, Any]] = []
    active_sid: str | None = None
    pre_plan_by_sid: dict[str, dict[str, Any]] = {}

    for item in clips:
        audio_path = manifest_path.parent / item["file"]
        if not audio_path.exists():
            print(f"[SKIP MISSING] {item['id']} ({item.get('speaker', '?')}, {item.get('condition', '?')}): file not recorded yet -> {audio_path}")
            missing_files += 1
            incomplete += 1
            results.append({"id": item["id"], "status": "missing_audio", "file": item["file"], "ok": False})
            continue

        executed += 1
        t0 = time.perf_counter()
        with audio_path.open("rb") as fh:
            resp = client.post(
                "/api/v1/speech/transcribe",
                files={"file": (audio_path.name, fh, "application/octet-stream")},
                data={"language_hint": item.get("language_hint", "")} if item.get("language_hint") else None,
            )
        stt_dt = time.perf_counter() - t0
        latencies.append(stt_dt)
        tr = resp.json() if resp.status_code == 200 else {"status": "error", "text": resp.text}
        transcript = tr.get("text", "")

        exp_actions = list(item.get("expected_actions") or [])
        exp_kind = item.get("expected_kind", "new_plan")
        required_tokens = list(item.get("critical_tokens") or [])
        is_corr = bool(item.get("is_correction", False))
        got_kind = "error"
        got_actions: list[str] = []
        ok = False
        eval_detail: dict[str, Any] = {}

        if transcript:
            ir = client.post(
                "/api/v1/commands/interpret",
                json={
                    "text": transcript,
                    "session_id": active_sid if is_corr else None,
                    "timezone": "Asia/Kolkata",
                    "input_source": "voice_stt",
                    "force_new_plan": not is_corr,
                },
            )
            if ir.status_code == 403:
                got_kind = "unsupported"
                got_actions = []
                ok = exp_kind == "unsupported"
            elif ir.status_code == 200:
                body = ir.json()
                plan = body.get("plan")
                post_snap = snapshot_plan(plan)
                if body.get("outcome") == "unsupported" or plan is None:
                    got_kind = "unsupported"
                    got_actions = []
                    ok = exp_kind == "unsupported"
                elif is_corr:
                    pre_snap = pre_plan_by_sid.get(active_sid or "")
                    corr_eval = evaluate_correction_transition(
                        pre_snap,
                        post_snap,
                        exp_actions,
                        expected_entities=item.get("expected_entities"),
                    )
                    got_kind = corr_eval["got_kind"]
                    got_actions = list(corr_eval["observed_ops"])
                    ok = corr_eval["ok"] and exp_kind == "correction"
                    eval_detail = corr_eval
                    if post_snap is not None and post_snap.get("session_id"):
                        active_sid = str(post_snap["session_id"])
                        pre_plan_by_sid[active_sid] = post_snap
                else:
                    got_kind = "new_plan"
                    plan_eval = evaluate_new_plan_response(plan, exp_actions, item.get("expected_entities"))
                    got_actions = list(plan_eval["got_actions"])
                    ok = plan_eval["ok"] and exp_kind == "new_plan"
                    eval_detail = plan_eval
                    if post_snap is not None and post_snap.get("session_id"):
                        active_sid = str(post_snap["session_id"])
                        pre_plan_by_sid[active_sid] = post_snap

        tok_ok = _token_fidelity_ok(transcript, required_tokens)
        if ok:
            passed += 1
        else:
            failed += 1
        if tok_ok:
            token_hits += 1

        results.append(
            {
                "id": item["id"],
                "status": "passed" if ok else "failed",
                "speaker": item.get("speaker"),
                "language": item.get("language"),
                "condition": item.get("condition"),
                "stt_seconds": round(stt_dt, 3),
                "stt_status": tr.get("status"),
                "transcript": transcript,
                "token_fidelity_ok": tok_ok,
                "intent_ok": ok,
                "ok": ok,
                "got_kind": got_kind,
                "got_actions": got_actions,
                "detail": eval_detail,
            }
        )
        print(
            f"[{'PASS' if ok else 'MISS'}] {item['id']} speaker={item.get('speaker')} lang={item.get('language')} "
            f"cond={item.get('condition')} stt_dt={stt_dt:.2f}s tok={'ok' if tok_ok else 'miss'} | "
            f"ref={item.get('reference_text')!r} | stt={transcript!r} | acts={got_actions}"
        )

    total_scheduled = len(clips)
    completion_rate = safe_rate_pct(executed, total_scheduled)
    accuracy_over_executed = safe_rate_pct(passed, executed)
    accuracy_over_scheduled = safe_rate_pct(passed, total_scheduled)
    token_rate = safe_rate_pct(token_hits, executed)

    report = {
        "mode": "audio_manifest",
        "total_scheduled": total_scheduled,
        "executed": executed,
        "passed": passed,
        "failed": failed,
        "skipped": missing_files,
        "blocked": 0,
        "incomplete": incomplete,
        "completion_rate_pct": completion_rate,
        "accuracy_over_executed_pct": accuracy_over_executed,
        "accuracy_over_scheduled_pct": accuracy_over_scheduled,
        "token_fidelity_pct": token_rate,
        "results": results,
    }
    if report_out:
        report_out.parent.mkdir(parents=True, exist_ok=True)
        report_out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    if executed == 0:
        print(f"\nNo recorded human audio files found (0/{total_scheduled} executed, {missing_files} missing). Record clips per docs/TEST_PLAN.md.")
        return 2
    latencies.sort()
    p50 = latencies[len(latencies) // 2]
    p95 = latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))]
    print(
        f"\nHuman Audio Result: passed={passed}/{executed} ({format_rate(accuracy_over_executed)}) "
        f"| scheduled={passed}/{total_scheduled} ({format_rate(accuracy_over_scheduled)}) "
        f"| skipped_missing={missing_files} | critical_tokens={token_hits}/{executed} "
        f"| STT p50={p50:.2f}s p95={p95:.2f}s max={max(latencies):.2f}s"
    )
    if missing_files > 0 and not allow_partial:
        print(f"ERROR: {missing_files} required audio recording(s) missing; pass --allow-partial to allow partial subset.")
        return 2
    return 0 if (failed == 0 and (allow_partial or incomplete == 0)) else 1


def _run_unseen_json(
    client: httpx.Client,
    eval_path: Path,
    report_out: Path | None = None,
    *,
    verify_side_effects: bool = True,
    seed_contacts: bool = False,
    allow_partial: bool = False,
) -> int:
    data = json.loads(eval_path.read_text(encoding="utf-8"))
    if seed_contacts:
        _seed_fixture_contacts(client, data)

    cases = data.get("cases", [])
    tz = data.get("timezone", "Asia/Kolkata")
    total_scheduled = len(cases)
    if total_scheduled == 0:
        print("No evaluation cases found.")
        return 1

    executed = 0
    passed = 0
    failed = 0
    skipped = 0
    blocked = 0
    incomplete = 0
    intent_ok_count = 0
    plan_ok_count = 0
    exec_eligible = 0
    exec_ok_count = 0
    side_effect_eligible = 0
    side_effect_ok_count = 0
    unintended = 0
    missing = 0
    sid: str | None = None
    pre_plan_by_sid: dict[str, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []
    ref_utc = datetime.now(timezone.utc)

    for idx, c in enumerate(cases):
        executed += 1
        exp_kind = c["expected_kind"]
        exp_acts = list(c.get("expected_actions") or [])
        exp_entities = c.get("expected_entities") or {}
        is_corr = bool(c.get("is_correction"))
        next_is_corr = idx + 1 < len(cases) and bool(cases[idx + 1].get("is_correction"))

        pre_persisted = snapshot_persisted_state(client) if verify_side_effects else None

        ir = client.post(
            "/api/v1/commands/interpret",
            json={
                "text": c["text"],
                "session_id": sid if is_corr else None,
                "timezone": tz,
                "input_source": c.get("input_source", "manual_text"),
                "force_new_plan": not is_corr,
            },
        )

        got_kind = f"http_{ir.status_code}"
        got_acts: list[str] = []
        intent_ok = False
        plan_ok = False
        exec_status_ok: bool | None = None
        side_effect_ok: bool | None = None
        case_errors: list[str] = []
        plan: dict[str, Any] | None = None

        if ir.status_code == 403:
            got_kind = "unsupported"
            intent_ok = exp_kind == "unsupported"
            plan_ok = intent_ok
            if not intent_ok:
                case_errors.append(f"unexpected_403_for_{exp_kind}")
            if verify_side_effects and pre_persisted is not None:
                post_persisted = snapshot_persisted_state(client)
                se = verify_persisted_side_effects(pre_persisted, post_persisted, None, expect_zero_side_effects=True)
                side_effect_eligible += 1
                side_effect_ok = se["ok"]
                if side_effect_ok:
                    side_effect_ok_count += 1
                else:
                    case_errors.extend(se["errors"])
        elif ir.status_code == 200:
            body = ir.json()
            plan = body.get("plan")
            post_snap = snapshot_plan(plan)
            if body.get("outcome") == "unsupported" or plan is None:
                got_kind = "unsupported"
                intent_ok = exp_kind == "unsupported"
                plan_ok = intent_ok
                if not intent_ok:
                    case_errors.append(f"unexpected_unsupported_for_{exp_kind}")
                if verify_side_effects and pre_persisted is not None:
                    post_persisted = snapshot_persisted_state(client)
                    se = verify_persisted_side_effects(pre_persisted, post_persisted, None, expect_zero_side_effects=True)
                    side_effect_eligible += 1
                    side_effect_ok = se["ok"]
                    if side_effect_ok:
                        side_effect_ok_count += 1
                    else:
                        case_errors.extend(se["errors"])
            elif is_corr:
                pre_snap = pre_plan_by_sid.get(sid or "")
                corr_eval = evaluate_correction_transition(
                    pre_snap,
                    post_snap,
                    exp_acts,
                    expected_entities=exp_entities,
                    ref_utc=ref_utc,
                )
                got_kind = corr_eval["got_kind"]
                got_acts = list(corr_eval["observed_ops"])
                intent_ok = (got_kind == exp_kind) and not corr_eval["missing_changes"] and not corr_eval["unexpected_changes"]
                plan_ok = corr_eval["ok"] and (exp_kind == "correction")
                if corr_eval["unexpected_changes"]:
                    unintended += len(corr_eval["unexpected_changes"])
                if corr_eval["missing_changes"]:
                    missing += len(corr_eval["missing_changes"])
                case_errors.extend(corr_eval["errors"])
                if post_snap is not None and post_snap.get("session_id"):
                    sid = str(post_snap["session_id"])
                    pre_plan_by_sid[sid] = post_snap
            else:
                got_kind = "new_plan"
                plan_eval = evaluate_new_plan_response(
                    plan,
                    exp_acts,
                    exp_entities,
                    expect_clarification=c.get("clarification_expected"),
                    expected_clarification_type=c.get("expected_clarification_type"),
                    expect_dependency=c.get("dependency_expected"),
                    ref_utc=ref_utc,
                )
                got_acts = list(plan_eval["got_actions"])
                intent_ok = plan_eval["intent_ok"] and (exp_kind == "new_plan")
                plan_ok = plan_eval["ok"] and (exp_kind == "new_plan")
                if plan_eval["unexpected_actions"]:
                    unintended += len(plan_eval["unexpected_actions"])
                if plan_eval["missing_actions"]:
                    missing += len(plan_eval["missing_actions"])
                case_errors.extend(plan_eval["errors"])
                if post_snap is not None and post_snap.get("session_id"):
                    sid = str(post_snap["session_id"])
                    pre_plan_by_sid[sid] = post_snap

            # Execute & verify actual persisted side effects on executable plans (deferring if next turn corrects this plan)
            if (
                verify_side_effects
                and pre_persisted is not None
                and plan is not None
                and exp_kind in {"new_plan", "correction"}
                and got_kind == exp_kind
                and not next_is_corr
                and not (plan.get("pending_clarifications") or [])
                and plan.get("status") != "cancelled"
            ):
                exec_eligible += 1
                side_effect_eligible += 1
                ap = client.post(
                    f"/api/v1/plans/{plan['id']}/approve",
                    json={"plan_version": plan["current_version"], "decision": "approved"},
                )
                if ap.status_code != 200:
                    exec_status_ok = False
                    side_effect_ok = False
                    case_errors.append(f"approve_http_{ap.status_code}")
                else:
                    ap_plan = ap.json()
                    ex = client.post(
                        f"/api/v1/plans/{plan['id']}/execute",
                        json={"plan_version": ap_plan["current_version"]},
                    )
                    if ex.status_code != 200:
                        exec_status_ok = False
                        side_effect_ok = False
                        case_errors.append(f"execute_http_{ex.status_code}")
                    else:
                        ex_plan = ex.json()
                        exec_status_ok, exec_errs = verify_execution_statuses(ex_plan)
                        if exec_status_ok:
                            exec_ok_count += 1
                        else:
                            case_errors.extend(exec_errs)
                        post_persisted = snapshot_persisted_state(client)
                        se = verify_persisted_side_effects(
                            pre_persisted,
                            post_persisted,
                            ex_plan,
                            expect_zero_side_effects=False,
                            expected_entities=exp_entities,
                            ref_utc=ref_utc,
                        )
                        side_effect_ok = se["ok"]
                        if side_effect_ok:
                            side_effect_ok_count += 1
                        else:
                            case_errors.extend(se["errors"])
            elif verify_side_effects and pre_persisted is not None and exp_kind in {"new_plan", "correction"} and got_kind == exp_kind:
                # Before execution, verify no premature persisted side effects occurred during interpret/correction
                post_persisted = snapshot_persisted_state(client)
                se_pre = verify_persisted_side_effects(pre_persisted, post_persisted, None, expect_zero_side_effects=True)
                if not se_pre["ok"]:
                    side_effect_eligible += 1
                    side_effect_ok = False
                    case_errors.extend(se_pre["errors"])
        else:
            case_errors.append(f"interpret_http_{ir.status_code}")

        if intent_ok:
            intent_ok_count += 1
        if plan_ok:
            plan_ok_count += 1

        complete_ok = (
            intent_ok
            and plan_ok
            and (exec_status_ok is not False)
            and (side_effect_ok is not False)
            and not case_errors
        )
        if complete_ok:
            passed += 1
        else:
            failed += 1
            print(f"[MISS] {c['id']}: exp=({exp_kind}, {exp_acts}) got=({got_kind}, {got_acts}) errs={case_errors}")

        results.append(
            {
                "id": c["id"],
                "category": c.get("category"),
                "ok": complete_ok,
                "intent_ok": intent_ok,
                "plan_ok": plan_ok,
                "execution_status_ok": exec_status_ok,
                "side_effect_ok": side_effect_ok,
                "complete_task_ok": complete_ok,
                "exp_kind": exp_kind,
                "exp_actions": exp_acts,
                "got_kind": got_kind,
                "got_actions": got_acts,
                "errors": case_errors,
            }
        )

    report = {
        "mode": "unseen_json",
        "total_scheduled": total_scheduled,
        "executed": executed,
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "blocked": blocked,
        "incomplete": incomplete,
        "intent_accuracy_pct": safe_rate_pct(intent_ok_count, executed),
        "plan_accuracy_pct": safe_rate_pct(plan_ok_count, executed),
        "execution_status_accuracy_pct": safe_rate_pct(exec_ok_count, exec_eligible),
        "side_effect_accuracy_pct": safe_rate_pct(side_effect_ok_count, side_effect_eligible),
        "complete_task_accuracy_pct": safe_rate_pct(passed, executed),
        "unintended": unintended,
        "missing": missing,
        "results": results,
    }
    if report_out:
        report_out.parent.mkdir(parents=True, exist_ok=True)
        report_out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(
        f"Unseen QA Summary: complete={passed}/{executed} ({format_rate(report['complete_task_accuracy_pct'])}) "
        f"| intent={format_rate(report['intent_accuracy_pct'])} | plan={format_rate(report['plan_accuracy_pct'])} "
        f"| exec={format_rate(report['execution_status_accuracy_pct'])} | side_effect={format_rate(report['side_effect_accuracy_pct'])} "
        f"| unintended={unintended} | missing={missing}"
    )
    return 0 if (failed == 0 and (allow_partial or incomplete == 0)) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="AutoCore human speech and unseen QA evaluation runner.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--audio-manifest", type=Path)
    parser.add_argument("--eval-json", type=Path)
    parser.add_argument("--report-out", type=Path)
    parser.add_argument("--seed-contacts", action="store_true", help="Seed synthetic fixture contacts before running --eval-json.")
    parser.add_argument("--no-side-effects", action="store_true", help="Skip approve/execute/persisted side-effect verification.")
    parser.add_argument("--allow-partial", action="store_true", help="Allow exiting 0 when some scheduled human recordings are missing if executed clips pass.")
    args = parser.parse_args()
    if not args.audio_manifest and not args.eval_json:
        parser.print_help()
        return 1

    with httpx.Client(base_url=args.base_url, timeout=60.0) as client:
        if args.audio_manifest:
            return _run_audio_manifest(client, args.audio_manifest, args.report_out, allow_partial=args.allow_partial)
        return _run_unseen_json(
            client,
            args.eval_json,
            args.report_out,
            verify_side_effects=not args.no_side_effects,
            seed_contacts=args.seed_contacts,
            allow_partial=args.allow_partial,
        )


if __name__ == "__main__":
    raise SystemExit(main())

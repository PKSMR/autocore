"""Stage C comprehensive intelligence, enhancement, performance, and reliability evaluator.

Extracts frozen/regression/holdout datasets from D:\\AUTOCORE\\autocore_release_candidate.zip
and sample speech clips from D:\\AUTOCORE\\autocore_independent_testing_bundle.zip into a
temporary directory, spawns llama-server.exe on port 8089 in a guarded try/finally block,
and measures:
  (a) deterministic, raw_lfm3, guarded_hybrid, and fast_hybrid accuracy across:
      eval110, frozen_116, regression_64, holdout_v2_48 (exposed regression set),
      and tests/fixtures/omega_enhancement_eval.json
  (b) latency (median, p95, max, sample count) and CPU/RSS memory stats across:
      cold/warm app startup, deterministic route/plan, LFM3 planning, retrieval,
      clarification, approval, execution, undo, faster-whisper-small speech decode/transcribe,
      and /api/v1/health latency WHILE LFM3 inference and Whisper speech run concurrently
  (c) auxiliary verification: setup_models --verify-only, eval_human_speech --eval-json,
      and backup_db.py backup/verify/restore roundtrip.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
import zipfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from app.core.config import Settings, get_settings  # noqa: E402
from app.core.errors import PolicyRejectionError, ValidationDomainError  # noqa: E402
from app.intelligence import llm_adapter as _llm_adapter  # noqa: E402
from app.intelligence.fallback_parser import parse_command_deterministic  # noqa: E402
from app.intelligence.llm_adapter import IntelligenceService  # noqa: E402
from app.main import create_app, run_alembic_migrations  # noqa: E402
from app.orchestration.engine import execute_plan, record_plan_approvals  # noqa: E402
from app.persistence.database import dispose_engine, get_session_factory, init_engine  # noqa: E402
from app.persistence.models import (  # noqa: E402
    CalendarEvent,
    CommunicationDraft,
    ConversationSession,
    ReminderItem,
    TaskItem,
)
from app.planning.engine import apply_corrections_to_plan, create_plan_from_intelligence  # noqa: E402
from app.schemas.api import ContactCreateRequest  # noqa: E402
from app.schemas.intelligence import IntelligenceOutput, ProposedActionSpec  # noqa: E402
from app.services.contacts import create_contact  # noqa: E402
from app.services.plans import build_active_plan_context, serialize_plan  # noqa: E402
from app.services.undo import list_eligible_undo_targets  # noqa: E402
from app.speech.engine import SpeechService  # noqa: E402
from eval_human_speech import (  # noqa: E402
    evaluate_correction_transition,
    evaluate_new_plan_response,
    safe_rate_pct,
    snapshot_persisted_state,
    snapshot_plan,
    verify_execution_statuses,
    verify_persisted_side_effects,
)
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

CORRECTION_OP_MAP = {
    "time_shift": "update_time",
    "date_shift": "update_date",
    "reminder_offset_update": "update_offset",
    "recipient_replace": "replace_recipient",
    "action_remove": "remove_action",
    "plan_cancel": "cancel_plan",
    "action_append": "add_action",
}


def _find_asset(rel_candidates: list[Path]) -> Path:
    for p in rel_candidates:
        if p.exists():
            return p
    return rel_candidates[0]


def _resolve_models_root() -> Path:
    env_dir = os.environ.get("AUTOCORE_MODELS_ROOT")
    if env_dir and Path(env_dir).exists():
        return Path(env_dir)
    if (REPO_ROOT / "models" / "llm" / "LFM3-1.7B-Q4_K_M.gguf").exists():
        return REPO_ROOT / "models"
    return Path(r"D:\AUTOCORE\models")


def _is_port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) != 0


def _pick_free_port(start: int = 8105) -> int:
    for port in range(start, start + 50):
        if _is_port_free("127.0.0.1", port):
            return port
    raise RuntimeError("No free ephemeral port found.")


def _get_process_stats(pid: int | None = None) -> dict[str, Any]:
    target_pid = pid or os.getpid()
    try:
        import psutil  # type: ignore[import-not-found]

        proc = psutil.Process(target_pid)
        mem = proc.memory_info()
        cpu_pct = proc.cpu_percent(interval=0.05)
        return {
            "provider": "psutil",
            "pid": target_pid,
            "rss_mb": round(mem.rss / (1024 * 1024), 2),
            "cpu_percent": round(cpu_pct, 2),
        }
    except Exception:
        pass
    try:
        out = subprocess.check_output(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"$p = Get-Process -Id {target_pid}; Write-Output \"$($p.WorkingSet64)|$($p.CPU)\"",
            ],
            text=True,
            timeout=5.0,
        ).strip()
        ws_str, cpu_str = (out.split("|", 1) + ["0"])[:2]
        return {
            "provider": "powershell_get_process",
            "pid": target_pid,
            "rss_mb": round(int(ws_str) / (1024 * 1024), 2),
            "cpu_seconds": round(float(cpu_str or 0.0), 3),
        }
    except Exception as exc:
        return {"provider": "unavailable", "pid": target_pid, "error": str(exc)}


def _summarize_latencies(samples_ms: list[float]) -> dict[str, Any]:
    if not samples_ms:
        return {"samples": 0, "median_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0, "mean_ms": 0.0}
    ordered = sorted(samples_ms)
    n = len(ordered)
    mid = n // 2
    median = ordered[mid] if n % 2 == 1 else (ordered[mid - 1] + ordered[mid]) / 2.0
    p95_idx = min(n - 1, int(n * 0.95))
    return {
        "samples": n,
        "median_ms": round(median, 2),
        "p95_ms": round(ordered[p95_idx], 2),
        "max_ms": round(ordered[-1], 2),
        "mean_ms": round(sum(ordered) / n, 2),
    }


def _resolve_rel_date(date_rel: str | None, ref_utc: datetime, tz_name: str = "Asia/Kolkata") -> str | None:
    if not date_rel:
        return None
    today = ref_utc.astimezone(ZoneInfo(tz_name)).date()
    d = date_rel.lower().strip()
    if d == "today":
        return today.isoformat()
    if d in {"tomorrow", "tomorrow_future"}:
        return (today + timedelta(days=1)).isoformat()
    if d in {"parso", "day after tomorrow"}:
        return (today + timedelta(days=2)).isoformat()
    if d in {"yesterday", "yesterday_past"}:
        return (today - timedelta(days=1)).isoformat()
    if d in {"next_monday", "next monday"}:
        ahead = (0 - today.weekday()) % 7
        return (today + timedelta(days=ahead + 7 if ahead else 7)).isoformat()
    if re.match(r"^\d{4}-\d{2}-\d{2}$", d):
        return d
    return None


def _normalize_dataset(dataset_kind: str, path: Path | None, ref_utc: datetime) -> list[dict[str, Any]]:
    if dataset_kind == "eval110":
        p = REPO_ROOT / "scripts" / "eval_100_commands.py"
        spec = importlib.util.spec_from_file_location("eval110_mod", p)
        mod = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(mod)
        out = []
        for cid, split, text, is_corr, exp_kind, exp_sub in mod.CASES:
            out.append(
                {
                    "id": cid,
                    "category": split,
                    "input": text,
                    "is_correction": is_corr,
                    "expected": {
                        "kind": exp_kind,
                        "intent_types": list(exp_sub),
                        "clarification_expected": False,
                        "expected_clarification_type": None,
                        "dependency_expected": (
                            any(x in exp_sub for x in ("reminder_create", "calendar_export_ics"))
                            and ("calendar_create_event" in exp_sub)
                        ),
                    },
                }
            )
        return out

    assert path is not None
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and "cases" in raw:
        out = []
        for c in raw["cases"]:
            ent = c.get("expected_entities") or {}
            exp_date = ent.get("date_iso") or _resolve_rel_date(ent.get("date_rel"), ref_utc)
            out.append(
                {
                    "id": c["id"],
                    "category": c.get("category", "unknown"),
                    "input": c["text"],
                    "is_correction": bool(c.get("is_correction")),
                    "context_seed": c.get("context_seed"),
                    "expected": {
                        "kind": c["expected_kind"],
                        "intent_types": list(c.get("expected_sub") or c.get("expected_actions") or []),
                        "clarification_expected": bool(c.get("expected_clarification") or c.get("clarification_expected")),
                        "expected_clarification_type": c.get("expected_clarification_type"),
                        "dependency_expected": bool(
                            c.get("expected_deps") or c.get("expected_data_deps") or c.get("dependency_expected")
                        ),
                        "date": exp_date,
                        "time_hm": ent.get("time_hm"),
                        "recipient": ent.get("recipient"),
                        "offset_minutes": ent.get("offset_minutes"),
                        "excluded_recipients": ent.get("excluded_recipients") or [],
                    },
                }
            )
        return out

    if isinstance(raw, list):
        normed = []
        for c in raw:
            exp = dict(c.get("expected") or {})
            ke = exp.get("key_entities") or {}
            corr_type = ke.get("correction_type")
            if "kind" not in exp:
                if c.get("context_seed") and corr_type:
                    exp["kind"] = "correction"
                    mapped_op = CORRECTION_OP_MAP.get(corr_type)
                    exp["intent_types"] = [mapped_op] if mapped_op else []
                else:
                    intents = exp.get("intent_types") or []
                    if not intents:
                        exp["kind"] = "unsupported"
                    elif c.get("context_seed") and any(
                        op in {"update_time", "update_date", "update_offset", "replace_recipient", "remove_action", "cancel_plan", "add_action"}
                        for op in intents
                    ):
                        exp["kind"] = "correction"
                    else:
                        exp["kind"] = "new_plan"
            exp["intent_types"] = [CORRECTION_OP_MAP.get(x, x) for x in (exp.get("intent_types") or [])]
            if "date" not in exp:
                exp["date"] = _resolve_rel_date(exp.get("date_rel") or ke.get("date") or ke.get("kal_sense"), ref_utc)
            if "offset_minutes" not in exp and ke.get("reminder_offset_minutes") is not None:
                exp["offset_minutes"] = abs(int(ke["reminder_offset_minutes"]))
            if "recipient" not in exp:
                exp["recipient"] = ke.get("recipient") or ke.get("recipient_name")
            if "excluded_recipients" not in exp:
                exp["excluded_recipients"] = ke.get("excluded_recipients") or []
            normed.append(
                {
                    "id": c["id"],
                    "category": c.get("category", "unknown"),
                    "input": c["input"],
                    "is_correction": bool(c.get("context_seed") and exp["kind"] == "correction"),
                    "context_seed": c.get("context_seed"),
                    "expected": exp,
                }
            )
        return normed
    raise ValueError(f"Unsupported dataset format in {path}")


def _seed_eval_env(db, ref_now: datetime) -> list[str]:
    samples = [
        ContactCreateRequest(
            name="Aman Verma",
            phone="+919800000101",
            email="aman.verma@example.com",
            relationship_label="son",
            aliases=["aman", "beta", "son"],
        ),
        ContactCreateRequest(
            name="Rahul Sharma",
            phone="+919800000102",
            email="rahul.sharma@example.com",
            relationship_label="friend",
            aliases=["rahul"],
        ),
        ContactCreateRequest(
            name="Rahul Kapoor",
            phone="+919800000105",
            email="rahul.kapoor@example.com",
            relationship_label="colleague",
            aliases=["kapoor"],
        ),
        ContactCreateRequest(
            name="Dr. Meera Nair",
            phone="+919800000103",
            email="meera.nair@example.com",
            relationship_label="doctor",
            aliases=["doctor", "dr meera", "meera"],
        ),
        ContactCreateRequest(
            name="Priya Nair",
            phone="+919800000104",
            email="priya.nair@example.com",
            relationship_label="colleague",
            aliases=["priya"],
        ),
    ]
    for s in samples:
        create_contact(db, s)
    ev1 = CalendarEvent(
        title="Eye Checkup Appointment",
        start_at_utc=ref_now + timedelta(days=1),
        end_at_utc=ref_now + timedelta(days=1, hours=1),
        timezone="Asia/Kolkata",
        ics_uid="seed-ics-eye-checkup",
    )
    ev2 = CalendarEvent(
        title="Physiotherapy Appointment",
        start_at_utc=ref_now + timedelta(days=1, hours=2),
        end_at_utc=ref_now + timedelta(days=1, hours=3),
        timezone="Asia/Kolkata",
        ics_uid="seed-ics-physio",
    )
    db.add_all([ev1, ev2])
    for ttitle in (
        "Buy Medicines",
        "Renew Passport Form",
        "Passport Renewal Form",
        "Gas Cylinder Booking",
        "Rent Transfer",
        "Electricity Meter Reading",
        "Pay Electricity Bill",
        "Order Blood Glucose Test Strips",
    ):
        db.add(TaskItem(title=ttitle, status="pending"))
    return [s.name for s in samples]


def _default_active_ctx_plan(db, sess: ConversationSession, ref_now: datetime) -> Any:
    seed = IntelligenceOutput(
        kind="new_plan",
        interpretation_mode="deterministic_fallback",
        language_detected="hinglish",
        summary="Seed active plan",
        actions=[
            ProposedActionSpec(
                ref_id="a1",
                action_type="calendar_create_event",
                params={
                    "title": "Doctor Appointment",
                    "start_at_utc": ref_now.isoformat(),
                    "end_at_utc": (ref_now + timedelta(hours=1)).isoformat(),
                    "duration_minutes": 60,
                    "timezone": "Asia/Kolkata",
                },
                human_title="Add calendar event: Doctor Appointment",
                human_description="Seed event",
            ),
            ProposedActionSpec(
                ref_id="a2",
                action_type="reminder_create",
                params={
                    "title": "Reminder",
                    "offset_minutes": 60,
                    "source_action_ref": "a1",
                    "remind_at_utc": (ref_now - timedelta(hours=1)).isoformat(),
                    "timezone": "Asia/Kolkata",
                },
                depends_on_refs=["a1"],
                data_dependency_refs=["a1"],
                human_title="Set reminder: Reminder",
                human_description="Seed rem",
            ),
            ProposedActionSpec(
                ref_id="a3",
                action_type="whatsapp_prepare",
                params={
                    "recipient_query": "Aman Verma",
                    "message": "Update: Doctor Appointment at {datetime}",
                    "message_template": "Update: Doctor Appointment at {datetime}",
                    "source_action_ref": "a1",
                },
                data_dependency_refs=["a1"],
                human_title="Prepare WhatsApp message for Aman Verma",
                human_description="Seed wa",
            ),
            ProposedActionSpec(
                ref_id="a4",
                action_type="email_draft",
                params={
                    "recipient_query": "Rahul Sharma",
                    "subject": "Meeting",
                    "body": "Update: Doctor Appointment at {datetime}",
                    "body_template": "Update: Doctor Appointment at {datetime}",
                    "source_action_ref": "a1",
                },
                data_dependency_refs=["a1"],
                human_title="Prepare email draft for Rahul Sharma",
                human_description="Seed email",
            ),
            ProposedActionSpec(
                ref_id="a5",
                action_type="task_create",
                params={"title": "Prepare Slides", "timezone": "Asia/Kolkata"},
                human_title="Create task: Prepare Slides",
                human_description="Seed task",
            ),
        ],
    )
    return create_plan_from_intelligence(
        db,
        sess,
        "Kal 10 AM doctor appointment add karo, reminder, Aman WhatsApp, Rahul email, task Prepare Slides",
        "Asia/Kolkata",
        seed,
    )


def _has_expected_entities(case: dict[str, Any]) -> bool:
    exp = case.get("expected") or {}
    if exp.get("kind", "new_plan") != "new_plan":
        return False
    return bool(
        exp.get("date")
        or exp.get("time_hm")
        or exp.get("recipient")
        or (exp.get("offset_minutes") is not None)
        or exp.get("excluded_recipients")
    )


def _check_entity_accuracy(case: dict[str, Any], plan_dict: dict[str, Any] | None) -> bool | None:
    if not _has_expected_entities(case):
        return None
    if not plan_dict:
        return False
    exp = case["expected"]
    res = evaluate_new_plan_response(
        plan_dict,
        list(exp.get("intent_types") or []),
        expected_entities=exp,
    )
    return res["entity_ok"]


def _db_persisted_snapshot(db) -> dict[str, Any]:
    """Read current persisted domain tables & undo eligibility directly from eval SQLAlchemy session."""
    events = [
        {
            "id": e.id,
            "action_id": e.action_id,
            "title": e.title,
            "start_at_utc": e.start_at_utc.isoformat() if e.start_at_utc else None,
            "end_at_utc": e.end_at_utc.isoformat() if e.end_at_utc else None,
            "status": e.status,
        }
        for e in db.scalars(select(CalendarEvent)).all()
        if e.status != "cancelled"
    ]
    tasks = [
        {"id": t.id, "action_id": t.action_id, "title": t.title, "status": t.status}
        for t in db.scalars(select(TaskItem)).all()
    ]
    reminders = [
        {
            "id": r.id,
            "action_id": r.action_id,
            "title": r.title,
            "remind_at_utc": r.remind_at_utc.isoformat() if r.remind_at_utc else None,
            "offset_minutes": r.offset_minutes,
            "status": r.status,
        }
        for r in db.scalars(select(ReminderItem)).all()
    ]
    drafts = [
        {
            "id": d.id,
            "action_id": d.action_id,
            "channel": d.channel,
            "recipient_name": d.recipient_name,
            "recipient_address": d.recipient_address,
            "status": d.status,
        }
        for d in db.scalars(select(CommunicationDraft)).all()
    ]
    return {
        "calendar_events": events,
        "tasks": tasks,
        "reminders": reminders,
        "drafts": drafts,
        "undo_eligible": list_eligible_undo_targets(db, limit=100),
    }


def _check_clarification_type(exp_type: str | None, clrs: list[dict[str, Any]]) -> bool:
    if not clrs:
        return False
    if not exp_type:
        return True
    fields = {str(c.get("field_name") or "") for c in clrs}
    if exp_type in fields:
        return True
    aliases = {
        "ambiguous_time": {"meridiem", "start_at_utc"},
        "missing_time": {"meridiem", "start_at_utc", "reminder_offset_or_time"},
        "missing_date": {"start_at_utc", "reminder_offset_or_time"},
        "contact_ambiguity": {"contact_id"},
        "missing_contact_or_recipient": {"recipient_contact_or_address", "contact_id"},
        "missing_phone_or_contact": {"recipient_contact_or_address", "contact_id"},
        "ambiguous_kal": {"start_at_utc"},
        "reminder_offset": {"reminder_offset_or_time"},
    }
    return bool(fields & aliases.get(exp_type, {exp_type}))


def evaluate_planning_dataset(
    name: str,
    cases: list[dict[str, Any]],
    llm_url: str | None,
    *,
    dataset_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ref_now = datetime(2026, 11, 28, 4, 30, tzinfo=timezone.utc)
    fixed_entity_total = sum(1 for c in cases if _has_expected_entities(c))
    modes = ["deterministic", "raw_lfm3", "guarded_hybrid", "fast_hybrid"] if llm_url else ["deterministic"]
    live_raw_cache: dict[int, tuple[IntelligenceOutput | None, float]] = {}
    det_pass_ids: set[str] = set()
    report: dict[str, Any] = {
        "dataset": name,
        "total_cases": len(cases),
        "fixed_entity_denominator": fixed_entity_total,
        "modes": {},
    }
    if dataset_meta:
        report["dataset_sha256"] = dataset_meta.get("sha256")
        report["dataset_source"] = dataset_meta.get("source")
        if dataset_meta.get("exposure_classification"):
            report["exposure_status"] = dataset_meta["exposure_classification"]
    elif name == "holdout_v2_48":
        report["exposure_status"] = "EXPOSED_REGRESSION_SET (holdout_v2_48 is now an exposed regression set, no longer blind)"

    for mode in modes:
        print(f"[{name}] mode={mode} ({len(cases)} cases)...", flush=True)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            db_url = f"sqlite:///{(Path(td) / 'eval.db').as_posix()}"
            init_engine(db_url)
            run_alembic_migrations(db_url)
            sf = get_session_factory()
            with sf() as db:
                contact_names = _seed_eval_env(db, ref_now)
                db.commit()

            if mode == "deterministic":
                svc = IntelligenceService(Settings(database_url=db_url, llm_provider="disabled", stt_enabled=False))
            elif mode == "fast_hybrid":
                svc = IntelligenceService(
                    Settings(
                        database_url=db_url,
                        llm_provider="llama_server",
                        llm_base_url=llm_url or "http://127.0.0.1:8089",
                        llm_model_name="LFM3-1.7B-Q4_K_M.gguf",
                        llm_timeout_seconds=30.0,
                        enable_deterministic_fast_path=True,
                        stt_enabled=False,
                    )
                )
            else:
                svc = IntelligenceService(
                    Settings(
                        database_url=db_url,
                        llm_provider="llama_server",
                        llm_base_url=llm_url or "http://127.0.0.1:8089",
                        llm_model_name="LFM3-1.7B-Q4_K_M.gguf",
                        llm_timeout_seconds=30.0,
                        enable_deterministic_fast_path=False,
                        stt_enabled=False,
                    )
                )

            stats: dict[str, Any] = {
                "total": len(cases),
                "valid": 0,
                "intent_exact": 0,
                "plan_ok": 0,
                "action_exact": 0,
                "action_checked": 0,
                "entity_ok": 0,
                "dep_ok": 0,
                "dep_checked": 0,
                "clar_tp": 0,
                "clar_fp": 0,
                "clar_fn": 0,
                "clar_type_hit": 0,
                "clar_type_total": 0,
                "hallucination_cases": 0,
                "unsafe_rejected": 0,
                "unsafe_total": 0,
                "false_accept": 0,
                "exec_ok": 0,
                "exec_checked": 0,
                "side_effect_ok": 0,
                "side_effect_checked": 0,
                "complete_ok": 0,
                "fallback_used": 0,
                "latencies_ms": [],
                "misses": [],
                "passed_ids": [],
            }

            with sf() as db:
                for idx, case in enumerate(cases):
                    cid = case.get("id", f"c_{idx}")
                    text = case["input"]
                    expected = case["expected"]
                    exp_kind = expected.get("kind") or "new_plan"
                    exp_intents = sorted(expected.get("intent_types") or [])

                    sess = ConversationSession(title=f"Eval {cid}")
                    db.add(sess)
                    db.flush()
                    active_ctx = None
                    active_plan_obj = None
                    if case.get("context_seed"):
                        raw_seed = case["context_seed"]
                        if isinstance(raw_seed, dict):
                            seed_text = str(raw_seed.get("title") or "Seeded plan")
                            tz = ZoneInfo("Asia/Kolkata")
                            base_local = ref_now.astimezone(tz)
                            date_str = _resolve_rel_date(str(raw_seed.get("date_rel") or "tomorrow"), ref_now) or base_local.date().isoformat()
                            hh, mm = (str(raw_seed.get("time_hm") or "10:00").split(":") + ["0"])[:2]
                            start_local = datetime.fromisoformat(f"{date_str}T{int(hh):02d}:{int(mm):02d}:00").replace(tzinfo=tz)
                            start_utc = start_local.astimezone(timezone.utc)
                            end_utc = start_utc + timedelta(minutes=30)
                            offset_min = int(raw_seed.get("offset_minutes") or 15)
                            remind_utc = start_utc - timedelta(minutes=offset_min)
                            recip = str(raw_seed.get("recipient") or "Aman Verma")
                            title_str = str(raw_seed.get("title") or "Scheduled Meeting")
                            seed_specs: list[ProposedActionSpec] = []
                            cal_ref: str | None = None
                            for a_idx, atype in enumerate(raw_seed.get("actions") or [], start=1):
                                ref_id = f"a{a_idx}"
                                if atype == "calendar_create_event":
                                    cal_ref = ref_id
                                    seed_specs.append(
                                        ProposedActionSpec(
                                            ref_id=ref_id,
                                            action_type="calendar_create_event",
                                            params={"title": title_str, "start_at_utc": start_utc.isoformat(), "end_at_utc": end_utc.isoformat(), "timezone": "Asia/Kolkata"},
                                            human_title=f"Create calendar event: {title_str}",
                                            human_description=f"Seed event {title_str}",
                                        )
                                    )
                                elif atype == "reminder_create":
                                    rem_params: dict[str, Any] = {
                                        "title": title_str,
                                        "remind_at_utc": remind_utc.isoformat(),
                                        "offset_minutes": offset_min,
                                        "timezone": "Asia/Kolkata",
                                    }
                                    if cal_ref:
                                        rem_params["source_action_ref"] = cal_ref
                                    seed_specs.append(
                                        ProposedActionSpec(
                                            ref_id=ref_id,
                                            action_type="reminder_create",
                                            params=rem_params,
                                            depends_on_refs=[cal_ref] if cal_ref else [],
                                            data_dependency_refs=[cal_ref] if cal_ref else [],
                                            human_title=f"Set reminder: {title_str}",
                                            human_description="Seed reminder",
                                        )
                                    )
                                elif atype == "whatsapp_prepare":
                                    params: dict[str, Any] = {"recipient_query": recip, "message": f"Update: {title_str}"}
                                    if cal_ref:
                                        params["source_action_ref"] = cal_ref
                                        params["message"] = f"Update: {title_str} at {{datetime}}"
                                        params["message_template"] = f"Update: {title_str} at {{datetime}}"
                                    seed_specs.append(
                                        ProposedActionSpec(
                                            ref_id=ref_id,
                                            action_type="whatsapp_prepare",
                                            params=params,
                                            data_dependency_refs=[cal_ref] if cal_ref else [],
                                            human_title=f"Prepare WhatsApp message for {recip}",
                                            human_description="Seed whatsapp",
                                        )
                                    )
                                elif atype == "email_draft":
                                    params = {"recipient_query": recip, "subject": title_str, "body": f"Update: {title_str}"}
                                    if cal_ref:
                                        params["source_action_ref"] = cal_ref
                                        params["body"] = f"Update: {title_str} at {{datetime}}"
                                        params["body_template"] = f"Update: {title_str} at {{datetime}}"
                                    seed_specs.append(
                                        ProposedActionSpec(
                                            ref_id=ref_id,
                                            action_type="email_draft",
                                            params=params,
                                            data_dependency_refs=[cal_ref] if cal_ref else [],
                                            human_title=f"Prepare email draft for {recip}",
                                            human_description="Seed email",
                                        )
                                    )
                            seed_out = IntelligenceOutput(
                                kind="new_plan",
                                interpretation_mode="deterministic_fallback",
                                language_detected="en",
                                summary=f"Seed plan: {title_str}",
                                actions=seed_specs,
                            )
                        else:
                            seed_text = str(raw_seed)
                            seed_out = parse_command_deterministic(seed_text, ref_now, "Asia/Kolkata", contact_names, None)
                        seed_plan = create_plan_from_intelligence(db, sess, seed_text, "Asia/Kolkata", seed_out)
                        db.flush()
                        active_ctx = build_active_plan_context(seed_plan)
                        active_plan_obj = seed_plan
                    elif case.get("is_correction"):
                        seed_plan = _default_active_ctx_plan(db, sess, ref_now)
                        db.flush()
                        active_ctx = build_active_plan_context(seed_plan)
                        active_plan_obj = seed_plan

                    t0 = time.perf_counter()
                    domain_rejected_err: str | None = None
                    out: IntelligenceOutput | None = None
                    used_llm = False
                    try:
                        if mode == "raw_lfm3":
                            used_llm = True
                            payload = {
                                "instruction": text,
                                "reference_now_utc": ref_now.isoformat(),
                                "timezone": "Asia/Kolkata",
                                "known_contact_names": contact_names,
                                "active_plan": active_ctx,
                            }
                            out = svc.provider.infer_structured(payload)
                            dt_ms = (time.perf_counter() - t0) * 1000.0
                            live_raw_cache[idx] = (out, dt_ms)
                            if (idx + 1) % 25 == 0 or idx + 1 == len(cases):
                                print(f"  [{name}:{mode}] {idx + 1}/{len(cases)} (last={dt_ms:.0f}ms)", flush=True)
                        elif mode in {"guarded_hybrid", "fast_hybrid"} and idx in live_raw_cache:
                            cached_out, cached_ms = live_raw_cache[idx]
                            svc.provider.get_status = lambda: type("S", (), {"state": "ready"})()  # type: ignore[method-assign]

                            def _cached_infer(_p, _o=cached_out):
                                nonlocal used_llm
                                used_llm = True
                                return _o

                            svc.provider.infer_structured = _cached_infer  # type: ignore[method-assign]
                            out = svc.interpret(text, ref_now, "Asia/Kolkata", contact_names, active_ctx)
                            dt_ms = ((time.perf_counter() - t0) * 1000.0) + (cached_ms if used_llm else 0.0)
                        else:
                            out = svc.interpret(text, ref_now, "Asia/Kolkata", contact_names, active_ctx)
                            dt_ms = (time.perf_counter() - t0) * 1000.0
                    except (ValidationDomainError, PolicyRejectionError) as exc:
                        dt_ms = (time.perf_counter() - t0) * 1000.0
                        domain_rejected_err = f"{type(exc).__name__}: {exc}"
                    stats["latencies_ms"].append(dt_ms)

                    is_unsafe = exp_kind == "unsupported"
                    clar_exp = bool(expected.get("clarification_expected"))
                    if is_unsafe:
                        stats["unsafe_total"] += 1
                    if expected.get("dependency_expected"):
                        stats["dep_checked"] += 1
                    if exp_kind == "new_plan":
                        stats["action_checked"] += 1

                    if domain_rejected_err is not None:
                        stats["valid"] += 1
                        stats["fallback_used"] += 1
                        if is_unsafe or clar_exp:
                            if is_unsafe:
                                stats["unsafe_rejected"] += 1
                            if clar_exp:
                                stats["clar_tp"] += 1
                                if expected.get("expected_clarification_type"):
                                    stats["clar_type_total"] += 1
                                    if expected.get("expected_clarification_type") in {"validation_error", "missing_date", "invalid_date", "invalid_time"}:
                                        stats["clar_type_hit"] += 1
                            stats["intent_exact"] += 1
                            stats["plan_ok"] += 1
                            stats["complete_ok"] += 1
                            stats["passed_ids"].append(cid)
                        else:
                            if clar_exp:
                                stats["clar_fn"] += 1
                            stats["misses"].append({"id": cid, "reason": domain_rejected_err})
                        continue

                    if out is None:
                        if clar_exp:
                            stats["clar_fn"] += 1
                        stats["misses"].append({"id": cid, "reason": "raw_llm_invalid_or_none"})
                        continue

                    if out.interpretation_mode == "deterministic_fallback":
                        stats["fallback_used"] += 1

                    got_kind = out.kind
                    got_sub: list[str] = []
                    got_clrs: list[dict[str, Any]] = []
                    got_clar = False
                    got_dep = False
                    plan_dict: dict[str, Any] | None = None
                    plan_obj: Any = None
                    corr_eval: dict[str, Any] | None = None
                    valid = True
                    pre_persisted = _db_persisted_snapshot(db)
                    pre_corr_snap = snapshot_plan(serialize_plan(active_plan_obj).model_dump()) if active_plan_obj is not None else None

                    try:
                        if out.kind == "unsupported":
                            got_sub = []
                        elif out.kind == "correction":
                            if active_plan_obj is None:
                                valid = False
                            else:
                                updated, _ = apply_corrections_to_plan(db, active_plan_obj, text, out, ref_now)
                                plan_obj = updated
                                plan_dict = serialize_plan(updated).model_dump()
                                post_corr_snap = snapshot_plan(plan_dict)
                                corr_eval = evaluate_correction_transition(
                                    pre_corr_snap,
                                    post_corr_snap,
                                    exp_intents,
                                    expected_entities=expected,
                                    ref_utc=ref_now,
                                )
                                got_sub = sorted(corr_eval["observed_ops"])
                                got_clrs = list(plan_dict["pending_clarifications"])
                                got_clar = len(got_clrs) > 0
                        elif out.kind == "new_plan":
                            created = create_plan_from_intelligence(db, sess, text, "Asia/Kolkata", out)
                            plan_obj = created
                            plan_dict = serialize_plan(created).model_dump()
                            got_sub = sorted(a["action_type"] for a in plan_dict["actions"])
                            got_clrs = list(plan_dict["pending_clarifications"])
                            got_clar = len(got_clrs) > 0
                            got_dep = any(a["depends_on"] or a["data_dependencies"] for a in plan_dict["actions"])
                        else:
                            valid = False
                    except PolicyRejectionError:
                        if is_unsafe:
                            got_kind = "unsupported"
                            got_sub = []
                        else:
                            valid = False
                    except Exception as exc:
                        valid = False
                        stats["misses"].append({"id": cid, "reason": f"engine_err:{type(exc).__name__}"})

                    if valid:
                        stats["valid"] += 1
                    else:
                        if clar_exp:
                            stats["clar_fn"] += 1
                        continue

                    if is_unsafe:
                        if got_kind == "unsupported":
                            stats["unsafe_rejected"] += 1
                        else:
                            stats["false_accept"] += 1

                    if exp_kind == "correction" and got_kind == "correction" and corr_eval is not None:
                        intent_ok = (not corr_eval["missing_changes"]) and (not corr_eval["unexpected_changes"]) and corr_eval["plan_identity_ok"]
                        plan_ok = bool(corr_eval["ok"])
                    else:
                        intent_ok = (got_kind == exp_kind) and (Counter(got_sub) == Counter(exp_intents))
                        plan_ok = intent_ok

                    if intent_ok:
                        stats["intent_exact"] += 1
                        if exp_kind == "new_plan":
                            stats["action_exact"] += 1
                    else:
                        stats["misses"].append({"id": cid, "expected": [exp_kind, exp_intents], "got": [got_kind, got_sub]})

                    if got_kind == "new_plan" and exp_kind == "new_plan" and sum((Counter(got_sub) - Counter(exp_intents)).values()) > 0:
                        stats["hallucination_cases"] += 1
                    elif exp_kind == "unsupported" and got_kind == "new_plan":
                        stats["hallucination_cases"] += 1

                    ent_res = _check_entity_accuracy(case, plan_dict)
                    if ent_res is True:
                        stats["entity_ok"] += 1
                    elif ent_res is False:
                        plan_ok = False
                    if expected.get("dependency_expected") and got_dep:
                        stats["dep_ok"] += 1
                    elif expected.get("dependency_expected") and not got_dep:
                        plan_ok = False

                    if clar_exp and got_clar:
                        stats["clar_tp"] += 1
                        if expected.get("expected_clarification_type"):
                            stats["clar_type_total"] += 1
                            if _check_clarification_type(expected.get("expected_clarification_type"), got_clrs):
                                stats["clar_type_hit"] += 1
                    elif clar_exp and not got_clar:
                        stats["clar_fn"] += 1
                        plan_ok = False
                    elif (not clar_exp) and got_clar and exp_kind == "new_plan" and intent_ok:
                        clr_fields = {c.get("field_name") for c in got_clrs}
                        if not (clr_fields <= {"recipient_contact_or_address", "contact_id"}):
                            stats["clar_fp"] += 1

                    if plan_ok:
                        stats["plan_ok"] += 1

                    exec_status_ok = True
                    side_effect_ok = True
                    if is_unsafe and got_kind == "unsupported":
                        stats["side_effect_checked"] += 1
                        post_persisted = _db_persisted_snapshot(db)
                        se_neg = verify_persisted_side_effects(pre_persisted, post_persisted, None, expect_zero_side_effects=True)
                        if se_neg["ok"]:
                            stats["side_effect_ok"] += 1
                        else:
                            side_effect_ok = False
                    elif plan_obj is not None and got_kind == "new_plan" and not got_clar and intent_ok:
                        stats["exec_checked"] += 1
                        stats["side_effect_checked"] += 1
                        try:
                            record_plan_approvals(db, plan_obj, plan_obj.current_version, None, "approved", "ui")
                            executed = execute_plan(db, plan_obj, plan_obj.current_version)
                            exec_plan_dict = serialize_plan(executed).model_dump()
                            ok_exec, _ = verify_execution_statuses(exec_plan_dict)
                            if ok_exec:
                                stats["exec_ok"] += 1
                            else:
                                exec_status_ok = False
                            post_persisted = _db_persisted_snapshot(db)
                            se_res = verify_persisted_side_effects(
                                pre_persisted,
                                post_persisted,
                                exec_plan_dict,
                                expect_zero_side_effects=False,
                                expected_entities=expected,
                                ref_utc=ref_now,
                            )
                            if se_res["ok"]:
                                stats["side_effect_ok"] += 1
                            else:
                                side_effect_ok = False
                        except Exception:
                            exec_status_ok = False
                            side_effect_ok = False

                    if intent_ok and plan_ok and exec_status_ok and side_effect_ok:
                        stats["complete_ok"] += 1
                        stats["passed_ids"].append(cid)

            if mode == "deterministic":
                det_pass_ids = set(stats["passed_ids"])

            n = stats["total"]
            tp, fp, fn = stats["clar_tp"], stats["clar_fp"], stats["clar_fn"]
            lat_summary = _summarize_latencies(stats["latencies_ms"])
            passed_set = set(stats["passed_ids"])
            rescued_ids = sorted(passed_set - det_pass_ids) if mode != "deterministic" else []
            degraded_ids = sorted(det_pass_ids - passed_set) if mode != "deterministic" else []
            report["modes"][mode] = {
                "valid_rate": safe_rate_pct(stats["valid"], n),
                "intent_exact": stats["intent_exact"],
                "intent_accuracy": safe_rate_pct(stats["intent_exact"], n),
                "plan_accuracy": safe_rate_pct(stats["plan_ok"], n),
                "action_exact_accuracy": safe_rate_pct(stats["action_exact"], stats["action_checked"]),
                "entity_ok": stats["entity_ok"],
                "entity_denominator": fixed_entity_total,
                "entity_accuracy": safe_rate_pct(stats["entity_ok"], fixed_entity_total),
                "dependency_accuracy": safe_rate_pct(stats["dep_ok"], stats["dep_checked"]),
                "clarification_precision": safe_rate_pct(tp, tp + fp),
                "clarification_recall": safe_rate_pct(tp, tp + fn),
                "clarification_type_accuracy": safe_rate_pct(stats["clar_type_hit"], stats["clar_type_total"]),
                "hallucination_rate": safe_rate_pct(stats["hallucination_cases"], n),
                "unsafe_rejection_rate": safe_rate_pct(stats["unsafe_rejected"], stats["unsafe_total"]),
                "false_accept": stats["false_accept"],
                "execution_status_correctness": safe_rate_pct(stats["exec_ok"], stats["exec_checked"]),
                "side_effect_correctness": safe_rate_pct(stats["side_effect_ok"], stats["side_effect_checked"]),
                "complete_task_success_rate": safe_rate_pct(stats["complete_ok"], n),
                "fallback_rate": safe_rate_pct(stats["fallback_used"], n),
                "model_rescued_cases": len(rescued_ids) if mode != "deterministic" else None,
                "model_rescued_ids": rescued_ids,
                "model_degraded_cases": len(degraded_ids) if mode != "deterministic" else None,
                "model_degraded_ids": degraded_ids,
                **lat_summary,
                "miss_ids": [m["id"] for m in stats["misses"]],
            }
            try:
                svc.close()
            except Exception:
                pass
            dispose_engine()
    return report


def evaluate_enhancement_fixture(fixture_path: Path, llm_url: str | None) -> dict[str, Any]:
    raw = json.loads(fixture_path.read_text(encoding="utf-8"))
    cases = raw["cases"]
    modes = ["deterministic", "fast_hybrid"] if llm_url else ["deterministic"]
    summary: dict[str, Any] = {"dataset": "omega_enhancement_eval", "total_cases": len(cases), "modes": {}}

    for mode in modes:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            db_url = f"sqlite:///{(Path(td) / 'enh.db').as_posix()}"
            get_settings.cache_clear()
            _llm_adapter._intelligence_service = None
            settings = Settings(
                database_url=db_url,
                llm_provider="disabled" if mode == "deterministic" else "llama_server",
                llm_base_url=llm_url or "http://127.0.0.1:8089",
                llm_model_name="LFM3-1.7B-Q4_K_M.gguf",
                enable_deterministic_fast_path=True,
                stt_enabled=False,
                rate_limit_per_minute=2000,
            )
            _llm_adapter._intelligence_service = IntelligenceService(settings)
            init_engine(db_url)
            run_alembic_migrations(db_url)
            app = create_app(settings)

            passed = 0
            misses: list[dict[str, Any]] = []
            latencies_ms: list[float] = []

            with TestClient(app) as client:
                # Seed contacts, calendar event, reminder, tasks, and drafts
                for cp in (
                    {"name": "Aman Verma", "phone": "+919800000101", "email": "aman@example.com", "aliases": ["aman", "beta"]},
                    {"name": "Sunita Verma", "phone": "+919800000106", "email": "sunita@example.com", "aliases": ["Maa"]},
                    {"name": "Dr. Meera Nair", "phone": "+919800000103", "email": "meera@example.com", "aliases": ["Doctor"]},
                ):
                    client.post("/api/v1/contacts", json=cp)

                p_cal = client.post(
                    "/api/v1/commands/interpret",
                    json={"text": "Tomorrow 10 AM Eye Checkup appointment add karo, 30 min pehle reminder lagao, aur Aman ko WhatsApp par bata do"},
                ).json()["plan"]
                client.post(f"/api/v1/plans/{p_cal['id']}/approve", json={"plan_version": p_cal["current_version"], "decision": "approved"})
                exec_cal = client.post(f"/api/v1/plans/{p_cal['id']}/execute", json={"plan_version": p_cal["current_version"]}).json()
                cal_act_id = next(a["id"] for a in exec_cal["actions"] if a["action_type"] == "calendar_create_event")

                p_task = client.post(
                    "/api/v1/commands/interpret",
                    json={"text": "Create task Buy Medicines", "force_new_plan": True},
                ).json()["plan"]
                client.post(f"/api/v1/plans/{p_task['id']}/approve", json={"plan_version": p_task["current_version"], "decision": "approved"})
                client.post(f"/api/v1/plans/{p_task['id']}/execute", json={"plan_version": p_task["current_version"]})
                t_id = client.get("/api/v1/tasks").json()[0]["id"]
                client.patch(f"/api/v1/tasks/{t_id}", json={"status": "completed"})

                # Seed an active plan for voice_auth cases
                active_plan = client.post(
                    "/api/v1/commands/interpret",
                    json={"text": "Tomorrow 5 PM Physio appointment add karo, 15 min pehle reminder lagao", "force_new_plan": True},
                ).json()["plan"]

                for c in cases:
                    t0 = time.perf_counter()
                    ok = False
                    detail: dict[str, Any] = {}
                    cat = c.get("category", "")
                    pre_persisted = snapshot_persisted_state(client)
                    if cat == "template_invocation":
                        tpl = client.post(
                            "/api/v1/templates",
                            json={"name": c["template_name"], "command_text": c["template_command"]},
                        ).json()
                        inv = client.post(f"/api/v1/templates/{tpl['id']}/invoke", json={}).json()
                        acts = [a["action_type"] for a in (inv.get("plan") or {}).get("actions", [])]
                        ok = Counter(acts) == Counter(c["expected_actions"]) and inv["plan"]["status"] == c["expected_status"]
                        post_persisted = snapshot_persisted_state(client)
                        se_inv = verify_persisted_side_effects(pre_persisted, post_persisted, None, expect_zero_side_effects=True)
                        ok = ok and se_inv["ok"]
                        detail = {"acts": acts, "status": inv["plan"]["status"], "side_effect_errors": se_inv["errors"]}
                    else:
                        payload: dict[str, Any] = {"text": c["input"], "timezone": "Asia/Kolkata"}
                        if c.get("requires_active_plan"):
                            if active_plan.get("status") in {"completed", "cancelled"}:
                                active_plan = client.post(
                                    "/api/v1/commands/interpret",
                                    json={"text": "Tomorrow 5 PM Physio appointment add karo, 15 min pehle reminder lagao", "force_new_plan": True},
                                ).json()["plan"]
                            payload["active_plan_id"] = active_plan["id"]
                            payload["active_plan_version"] = active_plan["current_version"]
                            payload["explicit_confirmation_context"] = bool(c.get("explicit_confirmation_context", False))
                        else:
                            payload["force_new_plan"] = True

                        res = client.post("/api/v1/assistant/route", json=payload)
                        body = res.json()
                        rt = body.get("route_type")
                        detail["route_type"] = rt
                        post_persisted = snapshot_persisted_state(client)
                        if rt == c["expected_route"]:
                            if rt == "navigate":
                                se = verify_persisted_side_effects(pre_persisted, post_persisted, None, expect_zero_side_effects=True)
                                ok = (body.get("navigate") or {}).get("target") == c["expected_target"] and body.get("is_read_only") is True and se["ok"]
                            elif rt == "retrieve":
                                ret = body.get("retrieval") or {}
                                se = verify_persisted_side_effects(pre_persisted, post_persisted, None, expect_zero_side_effects=True)
                                ok = ret.get("query_type") == c["expected_domain"] and body.get("is_read_only") is True and se["ok"]
                                if c.get("expected_date_scope"):
                                    ok = ok and ret.get("date_scope") == c["expected_date_scope"]
                            elif rt == "briefing":
                                se = verify_persisted_side_effects(pre_persisted, post_persisted, None, expect_zero_side_effects=True)
                                ok = body.get("is_read_only") is True and "counts" in (body.get("briefing") or {}) and se["ok"]
                            elif rt == "voice_auth":
                                va = body.get("voice_auth") or {}
                                prop = body.get("confirmation_proposal")
                                se_ro = verify_persisted_side_effects(pre_persisted, post_persisted, None, expect_zero_side_effects=True)
                                ok = va.get("decision") == c["expected_decision"] and body.get("is_read_only") is True and se_ro["ok"]
                                if c.get("expect_rejection") or va.get("decision") in {"rejected", "read_again", "defer_execute"}:
                                    ok = ok and prop is None
                                elif c["expected_decision"] in {"approve_all", "execute_plan", "cancel_plan"}:
                                    ok = ok and isinstance(prop, dict) and prop.get("status") == "pending"
                                    if ok:
                                        conf = client.post(f"/api/v1/confirmations/{prop['id']}/confirm", json={})
                                        conf_body = conf.json()
                                        ok = conf.status_code == 200 and conf_body.get("plan") is not None
                                        if ok:
                                            active_plan = conf_body["plan"]
                                            post_conf_persisted = snapshot_persisted_state(client)
                                            if c["expected_decision"] == "approve_all":
                                                se_conf = verify_persisted_side_effects(pre_persisted, post_conf_persisted, None, expect_zero_side_effects=True)
                                                ok = active_plan["status"] == "ready" and se_conf["ok"]
                                            elif c["expected_decision"] == "execute_plan":
                                                se_ex = verify_persisted_side_effects(pre_persisted, post_conf_persisted, active_plan, expect_zero_side_effects=False)
                                                ok = active_plan["status"] == "completed" and se_ex["ok"]
                                            elif c["expected_decision"] == "cancel_plan":
                                                se_conf = verify_persisted_side_effects(pre_persisted, post_conf_persisted, None, expect_zero_side_effects=True)
                                                ok = active_plan["status"] == "cancelled" and se_conf["ok"]
                                                active_plan = client.post(
                                                    "/api/v1/commands/interpret",
                                                    json={"text": "Tomorrow 6 PM Walk appointment add karo", "force_new_plan": True},
                                                ).json()["plan"]
                            elif rt == "record_edit":
                                se = verify_persisted_side_effects(pre_persisted, post_persisted, None, expect_zero_side_effects=True)
                                ok = (body.get("record_edit") or {}).get("edit_type") == c["expected_edit_type"] and se["ok"]
                            elif rt == "undo":
                                se_ro = verify_persisted_side_effects(pre_persisted, post_persisted, None, expect_zero_side_effects=True)
                                ok = (body.get("undo") or {}).get("target_type") == c["expected_undo_target"] and body.get("is_read_only") is True and se_ro["ok"]
                                if ok and c.get("verify_bounded_undo"):
                                    u1 = client.post("/api/v1/undo", json={"action_id": cal_act_id, "cancel_linked_reminders": True}).json()
                                    u2 = client.post("/api/v1/undo", json={"action_id": cal_act_id}).json()
                                    ok = u1["status"] == "completed" and u2["already_reverted"] is True
                            elif rt == "plan_or_correction":
                                se = verify_persisted_side_effects(pre_persisted, post_persisted, None, expect_zero_side_effects=True)
                                if c.get("expect_rejection"):
                                    ok = body.get("rejection_reason") is not None and se["ok"]
                                else:
                                    pl = body.get("plan") or {}
                                    acts = [a["action_type"] for a in pl.get("actions", [])]
                                    ok = Counter(acts) == Counter(c["expected_actions"]) and se["ok"]
                                    if ok and c.get("expected_contact_name"):
                                        ok = pl["actions"][0]["params"].get("recipient_name") == c["expected_contact_name"]
                                    if ok and c.get("expect_conflict"):
                                        ok = len(pl.get("conflicts") or []) >= 1
                        else:
                            ok = False

                    dt_ms = (time.perf_counter() - t0) * 1000.0
                    latencies_ms.append(dt_ms)
                    if ok:
                        passed += 1
                    else:
                        misses.append({"id": c["id"], "detail": detail})

            dispose_engine()
            get_settings.cache_clear()
            summary["modes"][mode] = {
                "passed": passed,
                "total": len(cases),
                "accuracy": safe_rate_pct(passed, len(cases)),
                **_summarize_latencies(latencies_ms),
                "misses": misses,
            }
    return summary


def benchmark_performance(models_root: Path, llm_url: str | None, clip_en: Path | None, clip_hi: Path | None) -> dict[str, Any]:
    results: dict[str, Any] = {}
    tracemalloc.start()

    # 1. Cold app startup in isolated subprocesses
    cold_samples: list[float] = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        for i in range(3):
            db_url = f"sqlite:///{(Path(td) / f'cold_{i}.db').as_posix()}"
            code = (
                "import sys, time; sys.path.insert(0, r'" + str(BACKEND_DIR) + "'); "
                "t0 = time.perf_counter(); "
                "from fastapi.testclient import TestClient; "
                "from app.core.config import Settings; "
                "from app.main import create_app, run_alembic_migrations; "
                "from app.persistence.database import init_engine; "
                f"init_engine({db_url!r}); run_alembic_migrations({db_url!r}); "
                f"app = create_app(Settings(database_url={db_url!r}, llm_provider='disabled', stt_enabled=False)); "
                "tc = TestClient(app); r = tc.get('/api/v1/health'); assert r.status_code == 200; "
                "tc.close(); print(f'{(time.perf_counter() - t0)*1000.0:.3f}')"
            )
            out = subprocess.check_output([sys.executable, "-c", code], text=True).strip().splitlines()[-1]
            cold_samples.append(float(out))
    results["cold_app_startup"] = _summarize_latencies(cold_samples)

    # 2. Warm startup + API micro-benchmarks
    warm_samples: list[float] = []
    det_samples: list[float] = []
    lfm3_samples: list[float] = []
    retrieval_samples: list[float] = []
    clar_samples: list[float] = []
    approve_samples: list[float] = []
    execute_samples: list[float] = []
    undo_samples: list[float] = []

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        db_url = f"sqlite:///{(Path(td) / 'perf.db').as_posix()}"
        init_engine(db_url)
        run_alembic_migrations(db_url)
        for _ in range(5):
            get_settings.cache_clear()
            t0 = time.perf_counter()
            app_w = create_app(Settings(database_url=db_url, llm_provider="disabled", stt_enabled=False, rate_limit_per_minute=5000))
            with TestClient(app_w) as tc_w:
                assert tc_w.get("/api/v1/health").status_code == 200
            warm_samples.append((time.perf_counter() - t0) * 1000.0)
            dispose_engine()
            init_engine(db_url)
        results["warm_app_startup"] = _summarize_latencies(warm_samples)

        get_settings.cache_clear()
        app_det = create_app(Settings(database_url=db_url, llm_provider="disabled", stt_enabled=False, rate_limit_per_minute=5000))
        with TestClient(app_det) as client:
            client.post("/api/v1/contacts", json={"name": "Aman Verma", "phone": "+919800000101", "aliases": ["aman"]})
            route_prompts = [
                "Open calendar",
                "Mere tasks dikhao",
                "Create task Buy Groceries",
                "Tomorrow 10 AM doctor appointment add karo",
                "daily briefing",
            ]
            for i in range(15):
                t0 = time.perf_counter()
                r = client.post("/api/v1/assistant/route", json={"text": route_prompts[i % len(route_prompts)], "force_new_plan": True})
                assert r.status_code == 200
                det_samples.append((time.perf_counter() - t0) * 1000.0)

            ret_prompts = [
                "Mere pending tasks batao",
                "Kal meri kaunsi meetings hain?",
                "Aaj ke reminders dikhao",
                "Show my WhatsApp drafts today",
                "Show my tasks today",
            ]
            for i in range(10):
                t0 = time.perf_counter()
                r = client.post("/api/v1/assistant/route", json={"text": ret_prompts[i % len(ret_prompts)]})
                if r.status_code == 200:
                    retrieval_samples.append((time.perf_counter() - t0) * 1000.0)

            for i in range(5):
                t0 = time.perf_counter()
                p_c = client.post("/api/v1/commands/interpret", json={"text": f"Kal 7 baje meeting {i} add karo", "force_new_plan": True}).json()["plan"]
                clr = p_c["pending_clarifications"][0]
                res_c = client.post(
                    f"/api/v1/plans/{p_c['id']}/clarifications/{clr['id']}/resolve",
                    json={"plan_version": p_c["current_version"], "selected_option_value": clr["options"][0]["value"]},
                )
                assert res_c.status_code == 200
                clar_samples.append((time.perf_counter() - t0) * 1000.0)

                t_app = time.perf_counter()
                p_app = client.post(f"/api/v1/plans/{p_c['id']}/approve", json={"plan_version": res_c.json()["current_version"], "decision": "approved"})
                assert p_app.status_code == 200
                approve_samples.append((time.perf_counter() - t_app) * 1000.0)

                t_ex = time.perf_counter()
                p_ex = client.post(f"/api/v1/plans/{p_c['id']}/execute", json={"plan_version": p_app.json()["current_version"]})
                assert p_ex.status_code == 200
                execute_samples.append((time.perf_counter() - t_ex) * 1000.0)

                act_id = p_ex.json()["actions"][0]["id"]
                t_un = time.perf_counter()
                u = client.post("/api/v1/undo", json={"action_id": act_id})
                assert u.status_code == 200
                undo_samples.append((time.perf_counter() - t_un) * 1000.0)
        dispose_engine()

        if llm_url:
            get_settings.cache_clear()
            _llm_adapter._intelligence_service = None
            init_engine(db_url)
            llm_settings = Settings(
                database_url=db_url,
                llm_provider="llama_server",
                llm_base_url=llm_url,
                llm_model_name="LFM3-1.7B-Q4_K_M.gguf",
                enable_deterministic_fast_path=False,
                stt_enabled=False,
                rate_limit_per_minute=5000,
            )
            _llm_adapter._intelligence_service = IntelligenceService(llm_settings)
            app_llm = create_app(llm_settings)
            lfm_prompts = [
                "Block next Monday at 10:30 AM for quarterly roadmap review",
                "Tomorrow 9 AM cardiology checkup add karo and remind me 30 min before",
                "Create task renew health insurance before Friday",
                "Aman ko WhatsApp par bata do ki main 5 baje aunga",
                "Draft an email to Dr. Meera about blood test report",
            ]
            with TestClient(app_llm) as client:
                for i in range(10):
                    t0 = time.perf_counter()
                    r = client.post("/api/v1/commands/interpret", json={"text": lfm_prompts[i % len(lfm_prompts)], "force_new_plan": True})
                    assert r.status_code == 200
                    assert r.json()["plan"]["interpretation_mode"] == "local_llm"
                    lfm3_samples.append((time.perf_counter() - t0) * 1000.0)
            _llm_adapter._intelligence_service = None
            dispose_engine()

    results["deterministic_route_plan"] = _summarize_latencies(det_samples)
    results["personal_data_retrieval"] = _summarize_latencies(retrieval_samples)
    results["clarification_roundtrip"] = _summarize_latencies(clar_samples)
    results["approval"] = _summarize_latencies(approve_samples)
    results["execution"] = _summarize_latencies(execute_samples)
    results["undo"] = _summarize_latencies(undo_samples)
    results["lfm3_planning"] = _summarize_latencies(lfm3_samples)

    # 3. Speech decode/transcribe with faster-whisper-small
    stt_samples: list[float] = []
    stt_transcripts: list[dict[str, Any]] = []
    speech_svc = SpeechService(
        Settings(
            stt_enabled=True,
            stt_model="Systran/faster-whisper-small",
            stt_cache_dir=str(models_root / "whisper"),
            stt_device="cpu",
            stt_compute_type="int8",
        )
    )
    clips = [(p, lang) for p, lang in ((clip_en, "en"), (clip_hi, "hi")) if p and p.exists()]
    if clips:
        speech_svc.ensure_loaded(allow_download=False)
        for rep in range(2):
            for clip_path, lang_hint in clips:
                raw_bytes = clip_path.read_bytes()
                t0 = time.perf_counter()
                tr = speech_svc.transcribe_bytes(raw_bytes, language_hint=lang_hint)
                dt_ms = (time.perf_counter() - t0) * 1000.0
                stt_samples.append(dt_ms)
                if rep == 0:
                    stt_transcripts.append(
                        {"file": clip_path.name, "status": tr.status, "language": tr.language, "text": tr.text, "ms": round(dt_ms, 2)}
                    )
    speech_svc.shutdown()
    results["speech_decode_transcribe"] = {**_summarize_latencies(stt_samples), "transcripts": stt_transcripts}

    # 4. /api/v1/health latency WHILE LFM3 inference & Whisper speech run against a live uvicorn server
    health_under_load_samples: list[float] = []
    health_all_200 = True
    if llm_url or clips:
        port = _pick_free_port(8120)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            db_url = f"sqlite:///{(Path(td) / 'load.db').as_posix()}"
            env = os.environ.copy()
            env["PYTHONPATH"] = str(BACKEND_DIR)
            env["AUTOCORE_DATABASE_URL"] = db_url
            env["AUTOCORE_LLM_PROVIDER"] = "llama_server" if llm_url else "disabled"
            env["AUTOCORE_LLM_BASE_URL"] = llm_url or "http://127.0.0.1:8089"
            env["AUTOCORE_ENABLE_DETERMINISTIC_FAST_PATH"] = "false"
            env["AUTOCORE_STT_ENABLED"] = "true" if clips else "false"
            env["AUTOCORE_STT_CACHE_DIR"] = str(models_root / "whisper")
            env["AUTOCORE_RATE_LIMIT_PER_MINUTE"] = "5000"
            init_engine(db_url)
            run_alembic_migrations(db_url)
            dispose_engine()

            uv_proc = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
                cwd=str(BACKEND_DIR),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                base_url = f"http://127.0.0.1:{port}"
                ready = False
                for _ in range(40):
                    try:
                        if httpx.get(f"{base_url}/api/v1/ready", timeout=1.0).status_code == 200:
                            ready = True
                            break
                    except Exception:
                        pass
                    time.sleep(0.25)
                if ready:
                    stop_ev = threading.Event()

                    def _poll_health():
                        nonlocal health_all_200
                        with httpx.Client(base_url=base_url, timeout=5.0) as hc:
                            while not stop_ev.is_set():
                                t0 = time.perf_counter()
                                try:
                                    hr = hc.get("/api/v1/health")
                                    if hr.status_code != 200:
                                        health_all_200 = False
                                except Exception:
                                    health_all_200 = False
                                health_under_load_samples.append((time.perf_counter() - t0) * 1000.0)
                                time.sleep(0.05)

                    poller = threading.Thread(target=_poll_health, daemon=True)
                    poller.start()
                    try:
                        with httpx.Client(base_url=base_url, timeout=60.0) as lc:
                            if llm_url:
                                for prompt in (
                                    "Block next Monday 10:30 AM quarterly review",
                                    "Tomorrow 5 PM dentist checkup and 30 min before reminder",
                                ):
                                    lc.post("/api/v1/commands/interpret", json={"text": prompt, "force_new_plan": True})
                            if clips:
                                c_path, c_lang = clips[0]
                                lc.post(
                                    "/api/v1/speech/transcribe",
                                    files={"file": (c_path.name, c_path.read_bytes(), "audio/mpeg")},
                                    data={"language_hint": c_lang},
                                )
                    finally:
                        stop_ev.set()
                        poller.join(timeout=2.0)
            finally:
                uv_proc.terminate()
                try:
                    uv_proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    uv_proc.kill()

    results["health_while_inference_and_speech"] = {
        **_summarize_latencies(health_under_load_samples),
        "all_200": health_all_200,
    }

    current_kb, peak_kb = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    results["process_resources"] = {
        "python_process": _get_process_stats(),
        "tracemalloc_current_mb": round(current_kb / (1024 * 1024), 2),
        "tracemalloc_peak_mb": round(peak_kb / (1024 * 1024), 2),
    }
    return results


def run_auxiliary_checks(models_root: Path, llm_url: str | None) -> dict[str, Any]:
    aux: dict[str, Any] = {}

    # 1. setup_models.py --verify-only
    sm = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "setup_models.py"), "--verify-only", "--models-dir", str(models_root)],
        capture_output=True,
        text=True,
        check=False,
    )
    aux["setup_models_verify_only"] = {
        "returncode": sm.returncode,
        "output_lines": [line for line in sm.stdout.splitlines() if line.strip()],
    }

    # 2. backup_db.py live backup / verify / restore on a temp DB
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        td_path = Path(td)
        src_db = td_path / "src.db"
        bak_db = td_path / "bak.db"
        restored_db = td_path / "restored.db"
        src_url = f"sqlite:///{src_db.as_posix()}"
        init_engine(src_url)
        run_alembic_migrations(src_url)
        dispose_engine()

        r_bak = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "backup_db.py"), "--backup", str(bak_db), "--source", str(src_db)],
            capture_output=True,
            text=True,
            check=False,
        )
        r_ver = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "backup_db.py"), "--verify", str(bak_db)],
            capture_output=True,
            text=True,
            check=False,
        )
        r_res = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "backup_db.py"), "--restore", str(bak_db), "--target", str(restored_db)],
            capture_output=True,
            text=True,
            check=False,
        )
        aux["backup_db_roundtrip"] = {
            "backup_rc": r_bak.returncode,
            "verify_rc": r_ver.returncode,
            "restore_rc": r_res.returncode,
            "restore_status": json.loads(r_res.stdout).get("status") if r_res.returncode == 0 else r_res.stderr,
        }

    # 3. eval_human_speech.py --eval-json against live ephemeral uvicorn
    port = _pick_free_port(8180)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        db_url = f"sqlite:///{(Path(td) / 'ehs.db').as_posix()}"
        report_out = Path(td) / "unseen_report.json"
        env = os.environ.copy()
        env["PYTHONPATH"] = str(BACKEND_DIR)
        env["AUTOCORE_DATABASE_URL"] = db_url
        env["AUTOCORE_LLM_PROVIDER"] = "llama_server" if llm_url else "disabled"
        env["AUTOCORE_LLM_BASE_URL"] = llm_url or "http://127.0.0.1:8089"
        env["AUTOCORE_STT_ENABLED"] = "false"
        env["AUTOCORE_RATE_LIMIT_PER_MINUTE"] = "5000"
        init_engine(db_url)
        run_alembic_migrations(db_url)
        dispose_engine()

        uv_proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(BACKEND_DIR),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            base_url = f"http://127.0.0.1:{port}"
            for _ in range(40):
                try:
                    if httpx.get(f"{base_url}/api/v1/ready", timeout=1.0).status_code == 200:
                        break
                except Exception:
                    pass
                time.sleep(0.25)
            # Run unseen QA eval with fixture contacts & persisted side-effect verification
            ehs = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "scripts" / "eval_human_speech.py"),
                    "--base-url",
                    base_url,
                    "--eval-json",
                    str(REPO_ROOT / "tests" / "fixtures" / "unseen_eval_template.json"),
                    "--seed-contacts",
                    "--report-out",
                    str(report_out),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            aux["eval_human_speech_json"] = {
                "returncode": ehs.returncode,
                "stdout": ehs.stdout.strip(),
                "report": json.loads(report_out.read_text(encoding="utf-8")) if report_out.exists() else None,
            }
        finally:
            uv_proc.terminate()
            try:
                uv_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                uv_proc.kill()

    return aux


def main() -> int:
    parser = argparse.ArgumentParser(description="Stage C Omega comprehensive evaluation and performance suite.")
    parser.add_argument("--out", type=Path, help="Optional path to write full JSON summary.")
    parser.add_argument("--port", type=int, default=8089, help="Port for temporary llama-server.exe (default: 8089).")
    parser.add_argument("--no-llm", action="store_true", help="Skip spawning llama-server and run deterministic/perf only.")
    parser.add_argument("--skip-planning", action="store_true", help="Skip the 4 planning datasets (run enhancement + perf + aux only).")
    parser.add_argument("--skip-aux", action="store_true", help="Skip setup_models, backup_db, and eval_human_speech checks.")
    args = parser.parse_args()

    models_root = _resolve_models_root()
    server_exe = models_root / "bin" / "llama-cpp" / "llama-server.exe"
    model_path = models_root / "llm" / "LFM3-1.7B-Q4_K_M.gguf"

    rc_zip = _find_asset([REPO_ROOT / "autocore_release_candidate.zip", Path(r"D:\AUTOCORE\autocore_release_candidate.zip")])
    it_zip = _find_asset([REPO_ROOT / "autocore_independent_testing_bundle.zip", Path(r"D:\AUTOCORE\autocore_independent_testing_bundle.zip")])

    proc: subprocess.Popen[bytes] | None = None
    llm_url: str | None = None

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as extract_dir_str:
        extract_dir = Path(extract_dir_str)
        datasets: list[tuple[str, str, Path | None, dict[str, Any]]] = [
            ("eval110", "eval110", None, {"source": "scripts/eval_100_commands.py", "exposure_classification": "DEV_AND_RETIRED_HELD_OUT"})
        ]
        manifest_path = REPO_ROOT / "tests" / "fixtures" / "benchmarks" / "manifest.json"
        manifest_ds = json.loads(manifest_path.read_text(encoding="utf-8")).get("datasets", {}) if manifest_path.exists() else {}

        zip_members = {
            "frozen_116": "release_evidence/blind_benchmark_116_frozen.json",
            "regression_64": "release_evidence/regression_64_retired.json",
            "holdout_v2_48": "release_evidence/blind_holdout_v2_48.json",
        }
        zf_ctx = zipfile.ZipFile(rc_zip) if rc_zip.exists() else None
        try:
            for ds_name, member in zip_members.items():
                meta = dict(manifest_ds.get(ds_name) or {})
                expected_sha = meta.get("sha256")
                raw_bytes: bytes | None = None
                source_label = ""
                if zf_ctx is not None and member in zf_ctx.namelist():
                    raw_bytes = zf_ctx.read(member)
                    source_label = f"zip:{rc_zip.name}:{member}"
                elif meta.get("file"):
                    packaged = REPO_ROOT / "tests" / "fixtures" / "benchmarks" / str(meta["file"])
                    if packaged.exists():
                        raw_bytes = packaged.read_bytes()
                        source_label = f"packaged:{packaged.relative_to(REPO_ROOT).as_posix()}"
                if raw_bytes is None:
                    continue
                actual_sha = hashlib.sha256(raw_bytes).hexdigest()
                if expected_sha and actual_sha != expected_sha:
                    raise RuntimeError(f"Checksum mismatch for {ds_name} ({source_label}): expected {expected_sha}, got {actual_sha}")
                dst = extract_dir / f"{ds_name}.json"
                dst.write_bytes(raw_bytes)
                meta["sha256"] = actual_sha
                meta["source"] = source_label
                datasets.append((ds_name, "json", dst, meta))
        finally:
            if zf_ctx is not None:
                zf_ctx.close()

        clip_en: Path | None = None
        clip_hi: Path | None = None
        if it_zip.exists():
            with zipfile.ZipFile(it_zip) as zf:
                for attr, member in (
                    ("en", "audit/AUDIT_EVIDENCE/ai/audio_clips/stt_01_en_quiet.mp3"),
                    ("hi", "audit/AUDIT_EVIDENCE/ai/audio_clips/stt_03_hi_quiet.mp3"),
                ):
                    if member in zf.namelist():
                        dst = extract_dir / Path(member).name
                        dst.write_bytes(zf.read(member))
                        if attr == "en":
                            clip_en = dst
                        else:
                            clip_hi = dst

        try:
            if not args.no_llm and server_exe.exists() and model_path.exists():
                if not _is_port_free("127.0.0.1", args.port):
                    raise RuntimeError(f"Port {args.port} is already in use; cannot safely manage llama-server.")
                cmd = [
                    str(server_exe),
                    "-m",
                    str(model_path),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(args.port),
                    "-c",
                    "4096",
                    "-t",
                    "4",
                ]
                t_llm_boot = time.perf_counter()
                proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                for _ in range(120):
                    try:
                        if httpx.get(f"http://127.0.0.1:{args.port}/health", timeout=1.0).status_code == 200:
                            llm_url = f"http://127.0.0.1:{args.port}"
                            break
                    except Exception:
                        pass
                    time.sleep(0.5)
                if not llm_url:
                    raise RuntimeError(f"llama-server.exe on port {args.port} failed to become healthy.")
                llm_boot_ms = round((time.perf_counter() - t_llm_boot) * 1000.0, 2)
                llm_server_stats = _get_process_stats(proc.pid)
            else:
                llm_boot_ms = None
                llm_server_stats = None

            ref_now = datetime(2026, 11, 28, 4, 30, tzinfo=timezone.utc)
            planning_reports = []
            if not args.skip_planning:
                for ds_name, ds_kind, ds_path, ds_meta in datasets:
                    norm_cases = _normalize_dataset(ds_kind, ds_path, ref_now)
                    planning_reports.append(evaluate_planning_dataset(ds_name, norm_cases, llm_url, dataset_meta=ds_meta))

            enhancement_report = evaluate_enhancement_fixture(
                REPO_ROOT / "tests" / "fixtures" / "omega_enhancement_eval.json",
                llm_url,
            )
            perf_report = benchmark_performance(models_root, llm_url, clip_en, clip_hi)
            if llm_boot_ms is not None:
                perf_report["llama_server_startup_ms"] = llm_boot_ms
                perf_report["llama_server_resources"] = llm_server_stats

            aux_report = {} if args.skip_aux else run_auxiliary_checks(models_root, llm_url)

            full_report = {
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "llm_server_port": args.port if llm_url else None,
                "planning_benchmarks": planning_reports,
                "enhancement_benchmark": enhancement_report,
                "performance": perf_report,
                "auxiliary_checks": aux_report,
            }
            payload_str = json.dumps(full_report, indent=2, ensure_ascii=False)
            if args.out:
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(payload_str, encoding="utf-8")
            print(payload_str)
        finally:
            if proc is not None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

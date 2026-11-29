from __future__ import annotations

import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.security import is_safe_local_or_https_url
from app.intelligence.llm_adapter import get_intelligence_service
from app.main import create_app, run_alembic_migrations
from app.persistence.database import dispose_engine, get_engine, init_engine
from app.schemas.intelligence import IntelligenceOutput, ProposedCorrection
from app.speech.engine import detect_audio_format


def _make_app(tmp_path: Path, name: str = "hardening.db", **kwargs):
    db_path = tmp_path / name
    db_url = f"sqlite:///{db_path.as_posix()}"
    settings = Settings(
        database_url=db_url,
        llm_provider="disabled",
        stt_enabled=False,
        rate_limit_per_minute=200,
        **kwargs,
    )
    init_engine(db_url)
    run_alembic_migrations(db_url)
    return create_app(settings), db_path, db_url


def test_interpret_decouples_sqlite_write_lock_during_slow_inference(tmp_path: Path, monkeypatch):
    app, _, _ = _make_app(tmp_path, "concurrent_lock.db")
    svc = get_intelligence_service()
    entered_infer = threading.Event()
    release_infer = threading.Event()

    orig_interpret = svc.interpret

    def _slow_interpret(*args, **kwargs):
        entered_infer.set()
        release_infer.wait(timeout=5.0)
        return orig_interpret(*args, **kwargs)

    monkeypatch.setattr(svc, "interpret", _slow_interpret)

    with TestClient(app) as client:
        with ThreadPoolExecutor(max_workers=2) as pool:
            fut_cmd = pool.submit(
                client.post,
                "/api/v1/commands/interpret",
                json={"text": "Tomorrow 10 AM dentist appointment"},
            )
            assert entered_infer.wait(timeout=2.0)

            # While slow inference runs, SQLite must NOT hold BEGIN IMMEDIATE write lock
            t0 = time.perf_counter()
            contact_res = client.post(
                "/api/v1/contacts",
                json={"name": "Concurrent Tester", "phone": "+919800001234"},
            )
            elapsed = time.perf_counter() - t0
            assert contact_res.status_code == 201
            assert elapsed < 1.5, f"Concurrent write blocked on inference: {elapsed:.2f}s"

            release_infer.set()
            cmd_res = fut_cmd.result(timeout=5.0)
            assert cmd_res.status_code == 200
            assert cmd_res.json()["plan"]["status"] in {"awaiting_approval", "ready"}


def test_concurrent_edit_invalidates_in_flight_correction_409(tmp_path: Path, monkeypatch):
    app, _, _ = _make_app(tmp_path, "concurrent_corr.db")
    with TestClient(app) as client:
        p = client.post(
            "/api/v1/commands/interpret",
            json={"text": "Tomorrow 10 AM doctor appointment"},
        ).json()["plan"]
        plan_id = p["id"]
        sid = p["session_id"]
        aid = p["actions"][0]["id"]

        svc = get_intelligence_service()
        entered_corr = threading.Event()
        release_corr = threading.Event()
        orig_interpret = svc.interpret

        def _slow_corr(text, *args, **kwargs):
            if "11" in text:
                entered_corr.set()
                release_corr.wait(timeout=5.0)
                return IntelligenceOutput(
                    kind="correction",
                    interpretation_mode="deterministic_fallback",
                    language_detected="en",
                    summary="Update time to 11 AM",
                    corrections=[ProposedCorrection(operation="update_time", target_hint="calendar", new_hour=11, new_minute=0, new_meridiem="am")],
                )
            return orig_interpret(text, *args, **kwargs)

        monkeypatch.setattr(svc, "interpret", _slow_corr)

        with ThreadPoolExecutor(max_workers=2) as pool:
            fut_corr = pool.submit(
                client.post,
                "/api/v1/commands/interpret",
                json={"text": "Change it to 11 AM", "session_id": sid},
            )
            assert entered_corr.wait(timeout=2.0)

            patch_res = client.patch(
                f"/api/v1/plans/{plan_id}/actions/{aid}",
                json={"plan_version": 1, "params": {"title": "Edited Concurrently"}},
            )
            assert patch_res.status_code == 200
            assert patch_res.json()["current_version"] == 2

            release_corr.set()
            corr_res = fut_corr.result(timeout=5.0)
            assert corr_res.status_code == 409
            assert corr_res.json()["error"]["code"] == "STALE_PLAN_VERSION"


def test_partial_approve_and_execute_keeps_plan_ready(tmp_path: Path):
    app, _, _ = _make_app(tmp_path, "partial_ready.db")
    with TestClient(app) as client:
        p = client.post(
            "/api/v1/commands/interpret",
            json={"text": "Tomorrow 10 AM doctor appointment and create task bring reports"},
        ).json()["plan"]
        cal_id = next(a["id"] for a in p["actions"] if a["action_type"] == "calendar_create_event")
        task_id = next(a["id"] for a in p["actions"] if a["action_type"] == "task_create")

        app_res = client.post(
            f"/api/v1/plans/{p['id']}/approve",
            json={"plan_version": 1, "decision": "approved"},
        )
        assert app_res.status_code == 200
        assert app_res.json()["status"] == "ready"

        exec_cal = client.post(
            f"/api/v1/plans/{p['id']}/execute",
            json={"plan_version": 1, "action_ids": [cal_id]},
        )
        assert exec_cal.status_code == 200
        body = exec_cal.json()
        assert body["status"] == "ready"
        by_id = {a["id"]: a for a in body["actions"]}
        assert by_id[cal_id]["status"] == "completed"
        assert by_id[task_id]["status"] == "ready"


def test_subprocess_crash_recovery_marks_unknown_outcome_no_double_exec(tmp_path: Path):
    db_path = tmp_path / "crash_recovery.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    backend_dir = Path(__file__).resolve().parents[1]
    child_code = f"""
import os, sys
sys.path.insert(0, {str(backend_dir)!r})
from datetime import datetime, timedelta, timezone
from app.main import run_alembic_migrations
from app.persistence.database import init_engine, get_session_factory, transactional_session
from app.persistence.models import ConversationSession
from app.schemas.actions import ActionStatus
from app.schemas.intelligence import IntelligenceOutput, ProposedActionSpec
from app.planning.engine import create_plan_from_intelligence
from app.orchestration.engine import record_plan_approvals

db_url = {db_url!r}
init_engine(db_url)
run_alembic_migrations(db_url)
sf = get_session_factory()
with sf() as db:
    with transactional_session(db):
        sess = ConversationSession(title="Crash test")
        db.add(sess)
        db.flush()
        intel = IntelligenceOutput(
            kind="new_plan",
            interpretation_mode="deterministic_fallback",
            language_detected="en",
            summary="Crash task",
            actions=[ProposedActionSpec(
                ref_id="a1",
                action_type="task_create",
                params={{"title": "Critical Task", "timezone": "Asia/Kolkata"}},
                human_title="Create task",
                human_description="Create task",
            )],
        )
        plan = create_plan_from_intelligence(db, sess, "Add task Critical Task", "Asia/Kolkata", intel)
        record_plan_approvals(db, plan, 1, None, "approved", "tap")
        act = plan.actions[0]
        act.status = ActionStatus.EXECUTING.value
        act.execution_claimed = True
        print("PLAN_ID=" + plan.id, flush=True)
    # Abruptly terminate child process without graceful SQLAlchemy dispose to simulate crash mid-execution
    os._exit(99)
"""
    proc = subprocess.run([sys.executable, "-c", child_code], capture_output=True, text=True, check=False)
    assert proc.returncode == 99, f"Unexpected child exit={proc.returncode} stderr={proc.stderr}"
    plan_id = next(line.split("=", 1)[1].strip() for line in proc.stdout.splitlines() if line.startswith("PLAN_ID="))

    # Restart AutoCore fresh against the wedged SQLite WAL DB
    app = create_app(Settings(database_url=db_url, llm_provider="disabled", stt_enabled=False))
    with TestClient(app) as client:
        plan_res = client.get(f"/api/v1/plans/{plan_id}")
        assert plan_res.status_code == 200
        act = plan_res.json()["actions"][0]
        assert act["status"] == "unknown_outcome"
        assert act["error_code"] == "INTERRUPTED_UNKNOWN_OUTCOME"

        # Executing again MUST NOT blindly run the unknown_outcome action
        re_exec = client.post(f"/api/v1/plans/{plan_id}/execute", json={"plan_version": 1})
        assert re_exec.status_code == 200
        assert re_exec.json()["actions"][0]["status"] == "unknown_outcome"
        assert client.get("/api/v1/tasks").json() == []


def test_security_headers_csp_ipv6_host_ssrf_and_multipart_stream_cap(tmp_path: Path):
    app, _, _ = _make_app(tmp_path, "security_checks.db", trusted_proxy_headers=True)
    with TestClient(app) as client:
        h = client.get("/api/v1/health", headers={"Host": "[::1]:8000"})
        assert h.status_code == 200
        assert "default-src 'self'" in h.headers.get("Content-Security-Policy", "")
        assert h.headers.get("X-Frame-Options") == "DENY"

        # Chunked/unlength multipart upload exceeding 10MB must be aborted cleanly before full decode
        big_chunk = b"--boundary\r\nContent-Disposition: form-data; name=\"file\"; filename=\"big.wav\"\r\n\r\n" + (b"A" * (10 * 1024 * 1024 + 128 * 1024))
        up = client.post(
            "/api/v1/speech/transcribe",
            headers={"Content-Type": "multipart/form-data; boundary=boundary"},
            content=big_chunk,
        )
        assert up.status_code == 200
        assert up.json()["status"] == "transcription_failed"

    assert detect_audio_format(b"\xff\xfe" + b"\x00" * 24) is None
    assert detect_audio_format(b"\xfe\xff" + b"\x00" * 24) is None
    assert detect_audio_format(b"RIFF\x24\x00\x00\x00WAVEfmt ") == "wav"
    assert detect_audio_format(b"ID3\x04\x00" + b"\x00" * 20) == "mp3"

    assert is_safe_local_or_https_url("https://0x7f000001/") is False
    assert is_safe_local_or_https_url("https://0177.0.0.1/") is False
    assert is_safe_local_or_https_url("https://2130706433/") is False
    assert is_safe_local_or_https_url("https://[::ffff:127.0.0.1]/") is False
    assert is_safe_local_or_https_url("https://localhost/") is False
    assert is_safe_local_or_https_url("http://localhost:8080/", allow_http_local=True) is True


def test_recompute_plan_states_unknown_outcome_with_awaiting_user_action(tmp_path: Path):
    from app.persistence.database import get_session_factory, transactional_session
    from app.persistence.models import ConversationSession
    from app.planning.engine import create_plan_from_intelligence, recompute_plan_states
    from app.schemas.actions import ActionStatus
    from app.schemas.intelligence import ProposedActionSpec

    _, _, db_url = _make_app(tmp_path, "mixed_unknown.db")
    sf = get_session_factory()
    with sf() as db:
        with transactional_session(db):
            sess = ConversationSession(title="Mixed unknown test")
            db.add(sess)
            db.flush()
            intel = IntelligenceOutput(
                kind="new_plan",
                interpretation_mode="deterministic_fallback",
                language_detected="en",
                summary="Mixed plan",
                actions=[
                    ProposedActionSpec(
                        ref_id="a1",
                        action_type="task_create",
                        params={"title": "Task One", "timezone": "Asia/Kolkata"},
                        human_title="Task One",
                        human_description="Task One",
                    ),
                    ProposedActionSpec(
                        ref_id="a2",
                        action_type="whatsapp_prepare",
                        params={"recipient_query": "Aman", "message": "Hi"},
                        human_title="WhatsApp",
                        human_description="WhatsApp",
                    ),
                ],
            )
            plan = create_plan_from_intelligence(db, sess, "Add task and WhatsApp Aman", "Asia/Kolkata", intel)
            plan.actions[0].status = ActionStatus.UNKNOWN_OUTCOME.value
            plan.actions[1].status = ActionStatus.AWAITING_USER_ACTION.value
            recompute_plan_states(db, plan)
            assert plan.status == "partially_completed"


def test_protected_demo_mode_enforces_token_auth_and_rejects_unauthenticated(tmp_path: Path):
    app, _, _ = _make_app(tmp_path, "demo_auth.db", demo_access_token="autocore-demo-secret-token")
    with TestClient(app) as client:
        # Health/readiness remain probeable; API routes enforce 401 UNAUTHENTICATED
        assert client.get("/api/v1/health").status_code == 200
        assert client.get("/api/v1/ready").status_code == 200

        unauth_plans = client.get("/api/v1/plans")
        assert unauth_plans.status_code == 401
        assert unauth_plans.json()["error"]["code"] == "UNAUTHENTICATED"

        wrong_tok = client.post(
            "/api/v1/commands/interpret",
            headers={"Authorization": "Bearer wrong-token"},
            json={"text": "Add task buy milk"},
        )
        assert wrong_tok.status_code == 401

        ok_tok = client.post(
            "/api/v1/commands/interpret",
            headers={"Authorization": "Bearer autocore-demo-secret-token"},
            json={"text": "Add task buy milk"},
        )
        assert ok_tok.status_code == 200
        assert ok_tok.json()["plan"]["actions"][0]["action_type"] == "task_create"


def test_sqlite_wal_backup_and_restore_roundtrip(tmp_path: Path):
    import contextlib
    import gc
    import sqlite3

    app, db_path, _ = _make_app(tmp_path, "live_primary.db")
    with TestClient(app) as client:
        client.post("/api/v1/contacts", json={"name": "Restore Contact", "phone": "+919800007777"})
        p = client.post(
            "/api/v1/commands/interpret",
            json={"text": "Tomorrow 10 AM dentist appointment and create task carry card"},
        ).json()["plan"]
        client.post(f"/api/v1/plans/{p['id']}/approve", json={"plan_version": 1, "decision": "approved"})
        ex = client.post(f"/api/v1/plans/{p['id']}/execute", json={"plan_version": 1}).json()
        assert ex["status"] == "completed"

    get_engine().dispose()
    gc.collect()
    backup_path = tmp_path / "autocore_backup.db"
    with contextlib.closing(sqlite3.connect(str(db_path))) as src, contextlib.closing(sqlite3.connect(str(backup_path))) as dst:
        src.backup(dst)
        dst.commit()

    # Verify independent restoration from backup into isolated target database path
    restored_path = tmp_path / "restored_autocore.db"
    with contextlib.closing(sqlite3.connect(str(backup_path))) as bsrc, contextlib.closing(sqlite3.connect(str(restored_path))) as rdst:
        bsrc.backup(rdst)
        rdst.commit()

    restored_url = f"sqlite:///{restored_path.as_posix()}"
    restored_app = create_app(Settings(database_url=restored_url, llm_provider="disabled", stt_enabled=False))
    with TestClient(restored_app) as client:
        assert len(client.get("/api/v1/contacts").json()) == 1
        assert len(client.get("/api/v1/calendar/events").json()) == 1
        assert len(client.get("/api/v1/tasks").json()) == 1
        got_plan = client.get(f"/api/v1/plans/{p['id']}").json()
        assert got_plan["status"] == "completed"
    dispose_engine()

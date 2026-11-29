from __future__ import annotations

from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.intelligence.router_service import route_utterance
from app.main import create_app, run_alembic_migrations
from app.persistence.database import dispose_engine, get_session_factory, init_engine
from app.persistence.models import (
    ConfirmationProposalRecord,
    TaskItem,
)
from app.services.portability import MAX_IMPORT_BYTES


def _make_app(tmp_path: Path, name: str = "aegis_adv.db", **kwargs):
    db_path = tmp_path / name
    db_url = f"sqlite:///{db_path.as_posix()}"
    defaults = {
        "database_url": db_url,
        "llm_provider": "disabled",
        "stt_enabled": False,
        "rate_limit_per_minute": 1000,
        "confirmation_ttl_seconds": 300,
    }
    defaults.update(kwargs)
    settings = Settings(**defaults)
    init_engine(db_url)
    run_alembic_migrations(db_url)
    return create_app(settings), db_url, settings


def _create_two_action_plan(client: TestClient) -> dict:
    res = client.post(
        "/api/v1/commands/interpret",
        json={
            "text": "Tomorrow 10 AM Dentist appointment add karo, 30 min pehle reminder lagao",
            "timezone": "Asia/Kolkata",
            "force_new_plan": True,
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["outcome"] == "plan_created"
    return body["plan"]


# ---------------------------------------------------------------------------
# Scenarios A–F: Fail-Closed Affirmative Grammar & Adversarial Voice Rejections
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_scenarios_a_to_f_fail_closed_affirmative_grammar_and_rejections():
    active_summary = {
        "plan_id": "pln_adv_1",
        "version": 1,
        "has_editable_actions": True,
        "actions": [
            {"id": "act_cal", "action_type": "calendar_create_event", "status": "awaiting_approval", "title": "Dentist"},
            {"id": "act_rem", "action_type": "reminder_create", "status": "awaiting_approval", "title": "Reminder 30m"},
            {"id": "act_wa", "action_type": "whatsapp_prepare", "status": "awaiting_approval", "title": "WhatsApp Aman"},
        ],
    }

    # Documented EN/HI/Hinglish positive commands + Unicode NFKC normalization
    positive_cases = [
        ("Approve all", "approve_all"),
        ("Approve the plan", "approve_all"),
        ("Sab approve karo", "approve_all"),
        ("Plan approve karo", "approve_all"),
        ("सभी कार्रवाइयों को मंज़ूरी दो", "approve_all"),
        ("Ａｐｐｒｏｖｅ　ａｌｌ！", "approve_all"),
        ("Reject the reminder", "reject_action"),
        ("Cancel this plan", "cancel_plan"),
        ("Execute approved actions", "execute_plan"),
        ("Plan phir se padho", "read_again"),
        ("Abhi execute mat karo", "defer_execute"),
    ]
    for utterance, expected_decision in positive_cases:
        res = route_utterance(
            utterance,
            has_active_plan=True,
            active_plan_id="pln_adv_1",
            active_plan_summary=active_summary,
        )
        assert res.route_type == "voice_auth", f"Failed on {utterance!r}"
        assert res.voice_auth is not None
        assert res.voice_auth.decision == expected_decision, f"Wrong decision for {utterance!r}"
        if expected_decision in {"read_again", "defer_execute"}:
            assert res.is_read_only is True
            assert res.requires_confirmation is False
        else:
            assert res.requires_confirmation is True

    # Adversarial phrases MUST reject with voice_auth.decision="rejected", is_read_only=True,
    # requires_confirmation=False, rejection_reason!=None, NEVER falling through to plan_or_correction!
    adversarial_rejections = [
        # Direct negation
        "Do not approve all",
        "Never approve the plan",
        "Do not cancel the plan",
        "Don't execute approved actions",
        "Plan approve mat karo",
        "Plan approve karo mat",
        "Abhi execute mat karna",
        "अभी मंज़ूरी मत देना",
        # Questions & explanations
        "How do I approve all?",
        "What happens if I cancel the plan?",
        "Please explain how to execute approved actions",
        "Can you tell me what approve means?",
        "Plan approve kaise karte hain?",
        # Hypothetical
        "If I approve all, what happens?",
        "Suppose I cancel the plan",
        "Imagine that I execute these actions",
        # Reported speech
        "I said approve the plan yesterday",
        "Aman told me to approve all",
        "Maine kal bola tha execute karna",
        # Mixed / contradictory
        "Approve all but do not approve the reminder",
        "Approve the event and reject the message",
        "Approve and execute everything",
        "Cancel the reminder but not the appointment",
        # Generic affirmations (even when forged explicit_confirmation_context=True!)
        "yes",
        "haan",
        "ok",
        "kar do",
        # Trailing unknown clauses & overly long padding
        "Approve all right after lunch tomorrow",
        "Plan approve karo aur extra kaam karo",
        "Approve all " + ("please " * 25),
    ]
    for phrase in adversarial_rejections:
        for has_plan in (True, False):
            res = route_utterance(
                phrase,
                has_active_plan=has_plan,
                active_plan_id="pln_adv_1" if has_plan else None,
                active_plan_summary=active_summary if has_plan else None,
                explicit_confirmation_context=True,  # Forged context must be ignored
            )
            assert res.route_type == "voice_auth", f"{phrase!r} fell through to {res.route_type}"
            assert res.is_read_only is True, phrase
            assert res.requires_confirmation is False, phrase
            assert res.rejection_reason, phrase
            assert res.voice_auth is not None
            assert res.voice_auth.decision == "rejected", phrase

    # Quoted content stays data (plan_or_correction), never voice_auth
    for quoted in (
        'Draft a message saying "approve all"',
        'Tell Rahul "cancel the plan"',
        'Create a task titled "execute approved actions"',
    ):
        res = route_utterance(
            quoted,
            has_active_plan=True,
            active_plan_id="pln_adv_1",
            active_plan_summary=active_summary,
        )
        assert res.route_type == "plan_or_correction", quoted
        assert res.voice_auth is None


# ---------------------------------------------------------------------------
# Scenarios G–K: Non-Mutating /assistant/route & ConfirmationProposal Lifecycle
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_scenarios_g_to_k_non_mutating_route_and_confirmation_lifecycle(tmp_path: Path):
    get_settings.cache_clear()
    app, _, _ = _make_app(tmp_path, "authz_lifecycle.db")
    try:
        with TestClient(app) as client:
            plan = _create_two_action_plan(client)
            pid = plan["id"]
            ver = plan["current_version"]

            # Forged explicit_confirmation_context=True with generic affirmation must NOT approve
            r_forged = client.post(
                "/api/v1/assistant/route",
                json={
                    "text": "yes",
                    "active_plan_id": pid,
                    "active_plan_version": ver,
                    "explicit_confirmation_context": True,
                },
            )
            assert r_forged.status_code == 200
            forged_body = r_forged.json()
            assert forged_body["route_type"] == "voice_auth"
            assert forged_body["is_read_only"] is True
            assert forged_body["requires_confirmation"] is False
            assert forged_body["voice_auth"]["decision"] == "rejected"
            assert forged_body["confirmation_proposal"] is None
            assert client.get(f"/api/v1/plans/{pid}").json()["status"] == "awaiting_approval"

            # Negated/question phrases via HTTP /assistant/route leave DB completely unchanged
            for bad_phrase in (
                "Do not approve all",
                "How do I approve all?",
                "If I approve all, what happens?",
                "I said approve the plan yesterday",
                "Approve all but do not approve the reminder",
                "Abhi execute mat karna",
            ):
                r_bad = client.post(
                    "/api/v1/assistant/route",
                    json={"text": bad_phrase, "active_plan_id": pid, "active_plan_version": ver},
                )
                assert r_bad.status_code == 200
                b = r_bad.json()
                assert b["route_type"] == "voice_auth"
                assert b["is_read_only"] is True
                assert b["requires_confirmation"] is False
                assert b["voice_auth"]["decision"] == "rejected"
                assert b["confirmation_proposal"] is None
            assert client.get(f"/api/v1/plans/{pid}").json()["status"] == "awaiting_approval"

            # read_again and defer_execute remain non-mutating reads without creating proposals
            for ro_phrase, exp_dec in (("Plan phir se padho", "read_again"), ("Abhi execute mat karo", "defer_execute")):
                r_ro = client.post(
                    "/api/v1/assistant/route",
                    json={"text": ro_phrase, "active_plan_id": pid, "active_plan_version": ver},
                )
                assert r_ro.status_code == 200
                ro_b = r_ro.json()
                assert ro_b["is_read_only"] is True
                assert ro_b["requires_confirmation"] is False
                assert ro_b["voice_auth"]["decision"] == exp_dec
                assert ro_b["confirmation_proposal"] is None

            # Reject reminder via /assistant/route -> creates proposal, does NOT mutate until /confirm
            r_rej = client.post(
                "/api/v1/assistant/route",
                json={"text": "Reject the reminder", "active_plan_id": pid, "active_plan_version": ver},
            )
            assert r_rej.status_code == 200
            rej_b = r_rej.json()
            assert rej_b["is_read_only"] is True
            assert rej_b["requires_confirmation"] is True
            prop_rej = rej_b["confirmation_proposal"]
            assert prop_rej is not None
            assert prop_rej["operation_type"] == "reject_action"
            assert prop_rej["status"] == "pending"
            # Plan and actions are STILL awaiting_approval in DB
            plan_snap = client.get(f"/api/v1/plans/{pid}").json()
            assert all(a["status"] == "awaiting_approval" for a in plan_snap["actions"])

            # Client cannot alter bound action_ids on /confirm -> 403 CONFIRMATION_TARGET_MISMATCH
            cal_action = next(a for a in plan_snap["actions"] if a["action_type"] == "calendar_create_event")
            tamper_confirm = client.post(
                f"/api/v1/confirmations/{prop_rej['id']}/confirm",
                json={"action_ids": [cal_action["id"]]},
            )
            assert tamper_confirm.status_code == 403
            assert tamper_confirm.json()["error"]["code"] == "CONFIRMATION_TARGET_MISMATCH"
            # Still pending & unmutated
            assert all(a["status"] == "awaiting_approval" for a in client.get(f"/api/v1/plans/{pid}").json()["actions"])

            # Cancel proposal works; cancelled proposal cannot be confirmed or renewed
            cancel_p = client.post(f"/api/v1/confirmations/{prop_rej['id']}/cancel")
            assert cancel_p.status_code == 200
            assert cancel_p.json()["status"] == "cancelled"
            assert client.post(f"/api/v1/confirmations/{prop_rej['id']}/confirm", json={}).status_code == 409
            assert client.post(f"/api/v1/confirmations/{prop_rej['id']}/renew").status_code == 409

            # Issue approve_all proposal -> edit plan -> proposal MUST be invalidated!
            r_app1 = client.post(
                "/api/v1/assistant/route",
                json={"text": "सभी कार्रवाइयों को मंज़ूरी दो", "active_plan_id": pid, "active_plan_version": ver},
            )
            assert r_app1.status_code == 200
            prop_stale = r_app1.json()["confirmation_proposal"]
            assert prop_stale is not None

            edit_res = client.patch(
                f"/api/v1/plans/{pid}/actions/{cal_action['id']}",
                json={"plan_version": ver, "params": {"title": "Updated Dentist Visit"}},
            )
            assert edit_res.status_code == 200
            new_ver = edit_res.json()["current_version"]
            assert new_ver == ver + 1

            stale_confirm = client.post(f"/api/v1/confirmations/{prop_stale['id']}/confirm", json={})
            assert stale_confirm.status_code == 409
            assert client.get(f"/api/v1/plans/{pid}").json()["status"] == "awaiting_approval"

            # Issue fresh approve_all proposal on new_ver, renew it, then confirm concurrently
            r_app2 = client.post(
                "/api/v1/assistant/route",
                json={"text": "Approve all", "active_plan_id": pid, "active_plan_version": new_ver},
            )
            assert r_app2.status_code == 200
            prop_app2 = r_app2.json()["confirmation_proposal"]
            assert prop_app2 is not None
            renewed = client.post(f"/api/v1/confirmations/{prop_app2['id']}/renew")
            assert renewed.status_code == 200
            assert renewed.json()["status"] == "pending"

            with ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(client.post, f"/api/v1/confirmations/{prop_app2['id']}/confirm", json={})
                f2 = pool.submit(client.post, f"/api/v1/confirmations/{prop_app2['id']}/confirm", json={})
                statuses = sorted([f1.result(timeout=5).status_code, f2.result(timeout=5).status_code])
            assert statuses == [200, 409]
            assert client.get(f"/api/v1/plans/{pid}").json()["status"] == "ready"

            # Replay same proposal again -> 409
            assert client.post(f"/api/v1/confirmations/{prop_app2['id']}/confirm", json={}).status_code == 409

            # Execute via /assistant/route -> proposal -> /confirm (executes once)
            r_exec = client.post(
                "/api/v1/assistant/route",
                json={"text": "Execute approved actions", "active_plan_id": pid, "active_plan_version": new_ver},
            )
            assert r_exec.status_code == 200
            assert r_exec.json()["is_read_only"] is True
            assert client.get(f"/api/v1/plans/{pid}").json()["status"] == "ready"
            prop_exec = r_exec.json()["confirmation_proposal"]
            assert prop_exec is not None

            exec_confirm = client.post(f"/api/v1/confirmations/{prop_exec['id']}/confirm", json={})
            assert exec_confirm.status_code == 200
            assert exec_confirm.json()["plan"]["status"] == "completed"
            assert len(client.get("/api/v1/calendar/events").json()) == 1
            assert len(client.get("/api/v1/reminders").json()) == 1

            # Quoted content via HTTP stays plan_or_correction and does NOT touch active plan
            r_quoted_http = client.post(
                "/api/v1/assistant/route",
                json={
                    "text": 'Create a task titled "execute approved actions"',
                    "active_plan_id": pid,
                    "active_plan_version": new_ver,
                    "force_new_plan": True,
                },
            )
            assert r_quoted_http.status_code == 200
            assert r_quoted_http.json()["route_type"] == "plan_or_correction"
            assert r_quoted_http.json()["plan"]["id"] != pid
            assert client.get(f"/api/v1/plans/{pid}").json()["status"] == "completed"

            # Cancel plan via /assistant/route -> proposal -> /confirm
            plan2 = _create_two_action_plan(client)
            r_cancel = client.post(
                "/api/v1/assistant/route",
                json={
                    "text": "Cancel this plan",
                    "active_plan_id": plan2["id"],
                    "active_plan_version": plan2["current_version"],
                },
            )
            assert r_cancel.status_code == 200
            assert r_cancel.json()["is_read_only"] is True
            assert client.get(f"/api/v1/plans/{plan2['id']}").json()["status"] == "awaiting_approval"
            c_cancel = client.post(
                f"/api/v1/confirmations/{r_cancel.json()['confirmation_proposal']['id']}/confirm",
                json={},
            )
            assert c_cancel.status_code == 200
            assert c_cancel.json()["plan"]["status"] == "cancelled"
    finally:
        dispose_engine()
        get_settings.cache_clear()


@pytest.mark.security
def test_confirmation_session_isolation_expiry_and_logout_invalidation(tmp_path: Path):
    get_settings.cache_clear()
    token = "aegis-session-isolation-secret"
    app, _, _ = _make_app(
        tmp_path,
        "authz_session_iso.db",
        protected_demo_mode=True,
        expose_diagnostics=False,
        demo_access_token=token,
    )
    try:
        with TestClient(app) as client_a, TestClient(app) as client_b:
            assert client_a.post("/api/v1/auth/session", json={"token": token}).status_code == 200
            assert client_b.post("/api/v1/auth/session", json={"token": token}).status_code == 200

            plan = _create_two_action_plan(client_a)
            r_prop = client_a.post(
                "/api/v1/assistant/route",
                json={
                    "text": "Approve all",
                    "active_plan_id": plan["id"],
                    "active_plan_version": plan["current_version"],
                },
            )
            assert r_prop.status_code == 200
            prop_id = r_prop.json()["confirmation_proposal"]["id"]

            # Session B cannot confirm, cancel, or renew Session A's proposal
            assert client_b.post(f"/api/v1/confirmations/{prop_id}/confirm", json={}).status_code == 403
            assert client_b.post(f"/api/v1/confirmations/{prop_id}/cancel").status_code == 403
            assert client_b.post(f"/api/v1/confirmations/{prop_id}/renew").status_code == 403
            assert client_a.get(f"/api/v1/plans/{plan['id']}").json()["status"] == "awaiting_approval"

            # Logout on Session A invalidates pending proposals for Session A
            assert client_a.post("/api/v1/auth/logout").status_code == 200
            with get_session_factory()() as db:
                row = db.get(ConfirmationProposalRecord, prop_id)
                assert row is not None and row.status == "invalidated"

            # Even if Session A logs in again (gets a new sid), old proposal stays invalidated & forbidden
            assert client_a.post("/api/v1/auth/session", json={"token": token}).status_code == 200
            assert client_a.post(f"/api/v1/confirmations/{prop_id}/confirm", json={}).status_code == 403

            # Expired proposal fails with 409 CONFIRMATION_EXPIRED until renewed
            r_prop2 = client_a.post(
                "/api/v1/assistant/route",
                json={
                    "text": "Approve all",
                    "active_plan_id": plan["id"],
                    "active_plan_version": plan["current_version"],
                },
            )
            prop2_id = r_prop2.json()["confirmation_proposal"]["id"]
            with get_session_factory()() as db:
                row2 = db.get(ConfirmationProposalRecord, prop2_id)
                assert row2 is not None
                row2.expires_at_utc = datetime.now(UTC) - timedelta(seconds=10)
                db.commit()

            exp_res = client_a.post(f"/api/v1/confirmations/{prop2_id}/confirm", json={})
            assert exp_res.status_code == 409
            assert exp_res.json()["error"]["code"] == "CONFIRMATION_EXPIRED"
            assert client_a.post(f"/api/v1/confirmations/{prop2_id}/renew").status_code == 200
            assert client_a.post(f"/api/v1/confirmations/{prop2_id}/confirm", json={}).status_code == 200
    finally:
        dispose_engine()
        get_settings.cache_clear()


# ---------------------------------------------------------------------------
# Scenarios L–M: Pre-Limit Retrieval Beyond Page Limit & Strict Undo Filtering
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_scenarios_l_m_retrieval_beyond_page_limit_and_strict_undo_filtering(tmp_path: Path):
    get_settings.cache_clear()
    app, _, _ = _make_app(tmp_path, "authz_ret_undo.db")
    try:
        with TestClient(app) as client:
            # Seed 25 pending tasks + 2 completed tasks so completed tasks sit beyond limit=20
            with get_session_factory()() as db:
                now = datetime.now(UTC)
                for idx in range(25):
                    db.add(
                        TaskItem(
                            title=f"Pending Bulk Task {idx:02d}",
                            due_at_utc=now + timedelta(hours=idx + 1),
                            status="pending",
                        )
                    )
                for idx in range(2):
                    db.add(
                        TaskItem(
                            title=f"Completed Target Task {idx}",
                            due_at_utc=now - timedelta(hours=idx + 1),
                            status="completed",
                            completed_at=now - timedelta(minutes=idx + 1),
                        )
                    )
                db.commit()

            r_ret = client.post("/api/v1/assistant/route", json={"text": "Maine kya complete kar liya?"})
            assert r_ret.status_code == 200
            ret_body = r_ret.json()["retrieval"]
            assert ret_body["total_count"] == 2
            assert ret_body["returned_count"] == 2
            assert ret_body["has_more"] is False
            assert all(item["status"] == "completed" for item in ret_body["items"])

            # Pending tasks > 20 -> returned_count=20, total_count=25, has_more=True
            r_pend = client.post("/api/v1/assistant/route", json={"text": "Mere pending tasks batao"})
            assert r_pend.status_code == 200
            pend_body = r_pend.json()["retrieval"]
            assert pend_body["total_count"] == 25
            assert pend_body["returned_count"] == 20
            assert pend_body["has_more"] is True

            # Execute a real task creation plan so one task action is eligible for undo
            p_task = client.post(
                "/api/v1/commands/interpret",
                json={"text": "Create task Buy Insulin", "force_new_plan": True},
            ).json()["plan"]
            assert client.post(
                f"/api/v1/plans/{p_task['id']}/approve",
                json={"plan_version": 1, "decision": "approved"},
            ).status_code == 200
            assert client.post(
                f"/api/v1/plans/{p_task['id']}/execute",
                json={"plan_version": 1},
            ).status_code == 200

            # Wrong target type ("undo last calendar event") MUST return [] and NO proposal
            r_wrong_type = client.post("/api/v1/assistant/route", json={"text": "undo last calendar event"})
            assert r_wrong_type.status_code == 200
            assert r_wrong_type.json()["undo_candidates"] == []
            assert r_wrong_type.json()["requires_confirmation"] is False
            assert r_wrong_type.json()["confirmation_proposal"] is None

            # Nonexistent entity query MUST return [] and NO proposal
            r_missing_entity = client.post("/api/v1/assistant/route", json={"text": "undo task nonexistent xyz"})
            assert r_missing_entity.status_code == 200
            assert r_missing_entity.json()["undo_candidates"] == []
            assert r_missing_entity.json()["requires_confirmation"] is False
            assert r_missing_entity.json()["confirmation_proposal"] is None

            # Matching undo ("undo last task") creates proposal without mutating until confirmed
            r_undo = client.post("/api/v1/assistant/route", json={"text": "undo last task"})
            assert r_undo.status_code == 200
            undo_b = r_undo.json()
            assert undo_b["is_read_only"] is True
            assert undo_b["requires_confirmation"] is True
            assert len(undo_b["undo_candidates"]) == 1
            prop_undo = undo_b["confirmation_proposal"]
            assert prop_undo is not None
            assert prop_undo["operation_type"] == "undo"
            # Task is still pending before confirmation
            with get_session_factory()() as db:
                t_row = db.scalars(select(TaskItem).where(TaskItem.title == "Buy Insulin")).first()
                assert t_row is not None and t_row.status == "pending"

            c_undo = client.post(f"/api/v1/confirmations/{prop_undo['id']}/confirm", json={})
            assert c_undo.status_code == 200
            assert c_undo.json()["undo_result"]["status"] == "completed"
            with get_session_factory()() as db:
                t_row_after = db.scalars(select(TaskItem).where(TaskItem.title == "Buy Insulin")).first()
                assert t_row_after is not None and t_row_after.status == "cancelled"
    finally:
        dispose_engine()
        get_settings.cache_clear()


# ---------------------------------------------------------------------------
# Scenarios N–Q: Streaming Import 413, Strict Booleans 422, Preview Hash & PWA MIME
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_scenarios_n_to_q_streaming_import_413_strict_bools_hash_and_webmanifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import app.main as main_mod

    get_settings.cache_clear()
    fake_dist = tmp_path / "frontend" / "dist"
    fake_dist.mkdir(parents=True)
    (fake_dist / "index.html").write_text("<html><body>PWA</body></html>", encoding="utf-8")
    (fake_dist / "manifest.webmanifest").write_text('{"name":"AutoCore"}', encoding="utf-8")

    db_url = f"sqlite:///{(tmp_path / 'import_stream.db').as_posix()}"
    settings = Settings(
        database_url=db_url,
        llm_provider="disabled",
        stt_enabled=False,
        rate_limit_per_minute=1000,
    )
    init_engine(db_url)
    run_alembic_migrations(db_url)

    fake_backend_app = tmp_path / "backend" / "app" / "main.py"
    fake_backend_app.parent.mkdir(parents=True)
    fake_backend_app.write_text("", encoding="utf-8")
    monkeypatch.setattr(main_mod, "__file__", str(fake_backend_app))
    monkeypatch.setattr(main_mod, "run_alembic_migrations", lambda *_a, **_kw: None)
    app = main_mod.create_app(settings)

    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as ac:
            # 1. .webmanifest MIME type is application/manifest+json
            manifest = await ac.get("/manifest.webmanifest")
            assert manifest.status_code == 200
            assert "application/manifest+json" in (manifest.headers.get("content-type") or "").lower()

            # 2. Chunked stream > MAX_IMPORT_BYTES without Content-Length aborts mid-stream with 413 PAYLOAD_TOO_LARGE
            async def _oversized_chunks() -> AsyncIterator[bytes]:
                yield b'{"schema_version":"1.0","tasks":[{"title":"'
                chunk = b"a" * (256 * 1024)
                for _ in range(9):  # > 2 MiB
                    yield chunk
                yield b'"}]}'

            r_chunked = await ac.post(
                "/api/v1/import/preview",
                headers={"Content-Type": "application/json"},
                content=_oversized_chunks(),
            )
            assert r_chunked.status_code == 413
            assert r_chunked.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"

            # 3. Content-Length > MAX_IMPORT_BYTES rejects immediately with 413
            r_cl = await ac.post(
                "/api/v1/import/apply",
                headers={"Content-Type": "application/json", "Content-Length": str(MAX_IMPORT_BYTES + 10)},
                content=b"{}",
            )
            assert r_cl.status_code == 413
            assert r_cl.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"

            # 4. String "false" / "true" on replace_existing in JSON body or non-bool query param -> 422
            valid_bundle = {
                "schema_version": "1.0",
                "tasks": [{"title": "Safe Task", "timezone": "Asia/Kolkata"}],
            }
            for bad_val in ("false", "true", 1, 0):
                r_bad_body = await ac.post(
                    "/api/v1/import/apply",
                    json={"bundle": valid_bundle, "replace_existing": bad_val},
                )
                assert r_bad_body.status_code == 422
            for bad_q in ("1", "0", "yes", "on"):
                r_bad_q = await ac.post(
                    f"/api/v1/import/apply?replace_existing={bad_q}",
                    json=valid_bundle,
                )
                assert r_bad_q.status_code == 422

            # Zero tasks persisted after rejected imports
            assert (await ac.get("/api/v1/tasks")).json() == []

            # 5. Preview hash verification on /import/apply
            prev = await ac.post("/api/v1/import/preview", json=valid_bundle)
            assert prev.status_code == 200
            prev_hash = prev.json()["preview_hash"]
            assert prev_hash

            mismatch = await ac.post(
                "/api/v1/import/apply",
                json={"bundle": valid_bundle, "expected_preview_hash": "0" * 64, "replace_existing": False},
            )
            assert mismatch.status_code == 422
            assert (await ac.get("/api/v1/tasks")).json() == []

            ok_apply = await ac.post(
                "/api/v1/import/apply",
                json={"bundle": valid_bundle, "expected_preview_hash": prev_hash, "replace_existing": False},
            )
            assert ok_apply.status_code == 200
            assert ok_apply.json()["created"]["tasks"] == 1
    finally:
        dispose_engine()
        get_settings.cache_clear()

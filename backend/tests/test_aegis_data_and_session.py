from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, validate_runtime_security
from app.core.errors import (
    NotFoundError,
    PolicyRejectionError,
    StalePlanVersionError,
    ValidationDomainError,
)
from app.core.security import (
    DEMO_SESSION_COOKIE_NAME,
    DemoSessionManager,
    OriginAndRateLimitMiddleware,
)
from app.main import create_app, run_alembic_migrations
from app.persistence.database import (
    create_autocore_engine,
    dispose_engine,
    init_engine,
    transactional_session,
)
from app.persistence.models import (
    ActionRecord,
    CommunicationDraft,
    ConfirmationProposalRecord,
    ConversationSession,
    DemoSessionRecord,
    Plan,
    TaskItem,
)
from app.schemas.actions import ActionStatus, ActionType, compute_params_hash
from app.services.confirmations import (
    ConfirmationProposalError,
    cancel_confirmation_proposal,
    consume_confirmation_proposal_atomic,
    create_confirmation_proposal,
    get_valid_proposal,
    invalidate_proposals_for_plan,
    invalidate_proposals_for_session,
    renew_confirmation_proposal,
)
from app.services.portability import (
    MAX_IMPORT_DEPTH,
    MAX_IMPORT_ENTITIES,
    apply_import_json,
    parse_strict_bool,
    preview_import_json,
)
from app.services.retrieval import query_personal_data
from app.services.undo import filter_undo_candidates, list_eligible_undo_targets


def _alembic_cfg(db_url: str) -> Config:
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _make_session_factory(db_url: str):
    engine = create_autocore_engine(db_url)
    return engine, sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


# ---------------------------------------------------------------------------
# 1. Migration 0003 & Models
# ---------------------------------------------------------------------------


def test_migration_0003_creates_and_downgrades_tables_and_cascades(tmp_path: Path):
    db_url = f"sqlite:///{(tmp_path / 'mig0003.db').as_posix()}"
    cfg = _alembic_cfg(db_url)

    command.upgrade(cfg, "0002_omega_enhancements")
    engine, _ = _make_session_factory(db_url)
    try:
        insp = inspect(engine)
        assert not insp.has_table("demo_sessions")
        assert not insp.has_table("confirmation_proposals")
    finally:
        engine.dispose()

    command.upgrade(cfg, "head")
    engine, SessionLocal = _make_session_factory(db_url)
    try:
        insp = inspect(engine)
        assert insp.has_table("demo_sessions")
        assert insp.has_table("confirmation_proposals")

        demo_cols = {c["name"] for c in insp.get_columns("demo_sessions")}
        assert {"sid", "token_fingerprint", "created_at_utc", "expires_at_utc", "revoked_at_utc"} <= demo_cols

        prop_cols = {c["name"] for c in insp.get_columns("confirmation_proposals")}
        assert {
            "id",
            "session_scope",
            "operation_type",
            "decision",
            "plan_id",
            "plan_version",
            "target_action_ids_json",
            "action_params_hashes_json",
            "target_record_id",
            "expected_record_revision",
            "cancel_linked_reminders",
            "summary_en",
            "summary_hi",
            "status",
            "created_at_utc",
            "expires_at_utc",
            "consumed_at_utc",
        } <= prop_cols

        # Cascade delete when plan is removed
        with SessionLocal() as db:
            with transactional_session(db):
                sess = ConversationSession(title="Cascade Test")
                db.add(sess)
                db.flush()
                plan = Plan(session_id=sess.id, source_transcript="add task test")
                db.add(plan)
                db.flush()
                prop = create_confirmation_proposal(
                    db,
                    session_scope="local",
                    operation_type="cancel_plan",
                    decision="cancelled",
                    plan_id=plan.id,
                    plan_version=1,
                )
                prop_id = prop.id

            with transactional_session(db):
                db.delete(db.get(Plan, plan.id))
            db.expire_all()
            assert db.get(ConfirmationProposalRecord, prop_id) is None
    finally:
        engine.dispose()

    command.downgrade(cfg, "0002_omega_enhancements")
    engine, _ = _make_session_factory(db_url)
    try:
        insp = inspect(engine)
        assert not insp.has_table("demo_sessions")
        assert not insp.has_table("confirmation_proposals")
    finally:
        engine.dispose()

    command.upgrade(cfg, "head")


# ---------------------------------------------------------------------------
# 2. Server-Controlled Confirmation Service
# ---------------------------------------------------------------------------


def _seed_plan_with_action(db) -> tuple[Plan, ActionRecord]:
    sess = ConversationSession(title="Confirm Test")
    db.add(sess)
    db.flush()
    plan = Plan(
        session_id=sess.id,
        current_version=1,
        status="awaiting_approval",
        source_transcript="Add task buy milk",
    )
    db.add(plan)
    db.flush()
    params = {"action_type": ActionType.TASK_CREATE.value, "title": "Buy milk"}
    act = ActionRecord(
        plan_id=plan.id,
        plan_version=1,
        action_type=ActionType.TASK_CREATE.value,
        execution_order=0,
        params_json='{"action_type":"task_create","title":"Buy milk"}',
        params_hash=compute_params_hash(ActionType.TASK_CREATE.value, params),
        required_capability="tasks",
        required_permission="write_tasks",
        requires_confirmation=True,
        risk_level="low",
        status=ActionStatus.AWAITING_APPROVAL.value,
        idempotency_key=f"idem_{plan.id}_0",
        human_title="Create task: Buy milk",
        human_description="Create task Buy milk",
    )
    db.add(act)
    db.flush()
    return plan, act


def test_confirmation_lifecycle_atomic_race_expiry_version_hash_and_session(tmp_path: Path):
    db_url = f"sqlite:///{(tmp_path / 'confirmations.db').as_posix()}"
    command.upgrade(_alembic_cfg(db_url), "head")
    engine, SessionLocal = _make_session_factory(db_url)
    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)

    try:
        with SessionLocal() as db:
            with transactional_session(db):
                plan, act = _seed_plan_with_action(db)
                proposal = create_confirmation_proposal(
                    db,
                    session_scope="sid_abc",
                    operation_type="approve_action",
                    decision="approved",
                    plan_id=plan.id,
                    plan_version=1,
                    target_action_ids=[act.id],
                    summary_en="Approve Buy milk",
                    summary_hi="Buy milk को स्वीकृत करें",
                    ttl_seconds=300,
                    now_utc=t0,
                )
                assert len(proposal.id) >= 24
                assert proposal.status == "pending"

            # Wrong session rejected
            with pytest.raises(PolicyRejectionError):
                get_valid_proposal(db, proposal.id, "sid_other", now_utc=t0 + timedelta(seconds=10))

            # Client cannot override bound action IDs
            with pytest.raises(ConfirmationProposalError) as exc_info:
                get_valid_proposal(
                    db,
                    proposal.id,
                    "sid_abc",
                    now_utc=t0 + timedelta(seconds=10),
                    expected_action_ids=["act_forged"],
                )
            assert exc_info.value.code == "CONFIRMATION_TARGET_MISMATCH"

            # Expiry enforced + renewal works when plan hasn't changed
            with pytest.raises(ConfirmationProposalError) as exp_err:
                get_valid_proposal(db, proposal.id, "sid_abc", now_utc=t0 + timedelta(seconds=301))
            assert exp_err.value.code == "CONFIRMATION_EXPIRED"

            with transactional_session(db):
                renewed = renew_confirmation_proposal(
                    db,
                    proposal.id,
                    "sid_abc",
                    ttl_seconds=120,
                    now_utc=t0 + timedelta(seconds=301),
                )
                assert renewed.status == "pending"

            # Concurrent atomic consumption: exactly 1 succeeds, 1 fails
            barrier = threading.Barrier(2)
            outcomes: list[str] = []
            lock = threading.Lock()
            consume_now = t0 + timedelta(seconds=310)

            def _worker():
                with SessionLocal() as worker_db:
                    barrier.wait()
                    try:
                        with transactional_session(worker_db):
                            consume_confirmation_proposal_atomic(
                                worker_db,
                                proposal.id,
                                "sid_abc",
                                now_utc=consume_now,
                            )
                        with lock:
                            outcomes.append("consumed")
                    except ConfirmationProposalError as err:
                        with lock:
                            outcomes.append(err.code)

            threads = [threading.Thread(target=_worker) for _ in range(2)]
            for th in threads:
                th.start()
            for th in threads:
                th.join()

            assert sorted(outcomes) == ["CONFIRMATION_NOT_PENDING", "consumed"]

            # Consumed proposals cannot be renewed or cancelled
            with pytest.raises(ConfirmationProposalError):
                renew_confirmation_proposal(db, proposal.id, "sid_abc", now_utc=consume_now)
            with pytest.raises(ConfirmationProposalError):
                cancel_confirmation_proposal(db, proposal.id, "sid_abc")

            # Plan version bump / params hash drift blocks consumption
            with transactional_session(db):
                p2 = create_confirmation_proposal(
                    db,
                    session_scope="sid_abc",
                    operation_type="approve_all",
                    decision="approved",
                    plan_id=plan.id,
                    now_utc=t0,
                )
                act_row = db.get(ActionRecord, act.id)
                assert act_row is not None
                act_row.params_hash = "tampered_or_edited_hash"
                db.flush()

            with pytest.raises(ConfirmationProposalError) as hash_err:
                consume_confirmation_proposal_atomic(db, p2.id, "sid_abc", now_utc=t0 + timedelta(seconds=5))
            assert hash_err.value.code == "CONFIRMATION_PARAMS_CHANGED"

            with transactional_session(db):
                plan_row = db.get(Plan, plan.id)
                assert plan_row is not None
                plan_row.current_version = 2
                db.flush()

            with pytest.raises(StalePlanVersionError):
                consume_confirmation_proposal_atomic(db, p2.id, "sid_abc", now_utc=t0 + timedelta(seconds=5))

            # Plan invalidation & session invalidation
            with transactional_session(db):
                act_row.params_hash = compute_params_hash(
                    ActionType.TASK_CREATE.value,
                    {"action_type": ActionType.TASK_CREATE.value, "title": "Buy milk"},
                )
                p3 = create_confirmation_proposal(
                    db,
                    session_scope="sid_xyz",
                    operation_type="execute_plan",
                    decision="execute",
                    plan_id=plan.id,
                    plan_version=2,
                    now_utc=t0,
                )
                count_plan = invalidate_proposals_for_plan(db, plan.id)
                assert count_plan >= 1
                assert db.get(ConfirmationProposalRecord, p3.id).status == "invalidated"

                p4 = create_confirmation_proposal(
                    db,
                    session_scope="sid_logout",
                    operation_type="undo",
                    decision="undo",
                    target_record_id=act.id,
                    expected_record_revision="rev_1",
                    now_utc=t0,
                )
                p5 = create_confirmation_proposal(
                    db,
                    session_scope="sid_logout",
                    operation_type="cancel_plan",
                    decision="cancel",
                    plan_id=plan.id,
                    plan_version=2,
                    now_utc=t0,
                )
                inv_cnt = invalidate_proposals_for_session(db, "sid_logout")
                assert inv_cnt == 2
                assert db.get(ConfirmationProposalRecord, p4.id).status == "invalidated"
                assert db.get(ConfirmationProposalRecord, p5.id).status == "invalidated"

            # Cancel proposal works for pending proposals and missing ID raises NotFoundError
            with transactional_session(db):
                p6 = create_confirmation_proposal(
                    db,
                    session_scope="local",
                    operation_type="cancel_plan",
                    decision="cancel",
                    plan_id=plan.id,
                    plan_version=2,
                    now_utc=t0,
                )
                cancelled = cancel_confirmation_proposal(db, p6.id, "local")
                assert cancelled.status == "cancelled"
            with pytest.raises(NotFoundError):
                get_valid_proposal(db, "nonexistent_proposal", "local")
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# 3. Durable Sessions, Token Rotation, PWA Allowlist, Runtime Security
# ---------------------------------------------------------------------------


def test_durable_session_logout_and_token_rotation_across_restart(tmp_path: Path):
    db_file = tmp_path / "durable_sessions.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    token_v1 = "aegis-demo-token-version-1"
    token_v2 = "aegis-demo-token-version-2"

    settings_v1 = Settings(
        database_url=db_url,
        llm_provider="disabled",
        stt_enabled=False,
        expose_diagnostics=False,
        protected_demo_mode=True,
        demo_access_token=token_v1,
        rate_limit_per_minute=500,
    )
    init_engine(db_url)
    run_alembic_migrations(db_url)

    try:
        app1 = create_app(settings_v1)
        with TestClient(app1) as c1:
            login = c1.post("/api/v1/auth/session", json={"token": token_v1})
            assert login.status_code == 200
            cookie_stay = login.cookies.get(DEMO_SESSION_COOKIE_NAME)
            assert cookie_stay

            # Also create a second session that logs out (and has a pending confirmation proposal)
            with TestClient(app1) as c_logout:
                login2 = c_logout.post("/api/v1/auth/session", json={"token": token_v1})
                assert login2.status_code == 200
                cookie_logged_out = login2.cookies.get(DEMO_SESSION_COOKIE_NAME)
                assert cookie_logged_out
                _, sid2 = app1.state.demo_auth.verify_session_cookie(cookie_logged_out)
                assert sid2 is not None

                # Seed pending proposal tied to sid2
                from app.persistence.database import get_session_factory

                with get_session_factory()() as db, transactional_session(db):
                    p = create_confirmation_proposal(
                        db,
                        session_scope=sid2,
                        operation_type="cancel_plan",
                        decision="cancel",
                    )
                    prop_id = p.id

                logout_res = c_logout.post("/api/v1/auth/logout")
                assert logout_res.status_code == 200

                # Logout must durably revoke demo_sessions and invalidate sid2 proposals
                with get_session_factory()() as db:
                    sess_row = db.get(DemoSessionRecord, sid2)
                    assert sess_row is not None and sess_row.revoked_at_utc is not None
                    prop_row = db.get(ConfirmationProposalRecord, prop_id)
                    assert prop_row is not None and prop_row.status == "invalidated"

        # Simulate full process restart with fresh app + fresh DemoSessionManager (same token_v1)
        app2 = create_app(settings_v1)
        with TestClient(app2) as c2:
            c2.cookies.set(DEMO_SESSION_COOKIE_NAME, cookie_stay)
            assert c2.get("/api/v1/capabilities").status_code == 200

            # Logged-out cookie from previous process must stay 401 after restart
            with TestClient(app2) as c2_replayed:
                c2_replayed.cookies.set(DEMO_SESSION_COOKIE_NAME, cookie_logged_out)
                assert c2_replayed.get("/api/v1/capabilities").status_code == 401

        # Simulate token rotation on restart -> prior valid cookie_stay must now be 401
        settings_v2 = Settings(
            database_url=db_url,
            llm_provider="disabled",
            stt_enabled=False,
            expose_diagnostics=False,
            protected_demo_mode=True,
            demo_access_token=token_v2,
            rate_limit_per_minute=500,
        )
        app3 = create_app(settings_v2)
        with TestClient(app3) as c3:
            c3.cookies.set(DEMO_SESSION_COOKIE_NAME, cookie_stay)
            assert c3.get("/api/v1/capabilities").status_code == 401
    finally:
        dispose_engine()

    # Pure non-DB standalone unit mode works when _SessionLocal is None
    mgr = DemoSessionManager("standalone-secret", ttl_seconds=120)
    ck, _, _ = mgr.create_session_cookie(now=5000)
    assert mgr.verify_session_cookie(ck, now=5010)[0] is True
    assert mgr.revoke_session_cookie(ck, now=5015) is True
    assert mgr.verify_session_cookie(ck, now=5020)[0] is False


def test_pwa_public_allowlist_traversal_rejection_and_runtime_security(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import app.main as main_mod

    # validate_runtime_security fail-closed checks
    with pytest.raises(ValueError):
        validate_runtime_security(Settings(protected_demo_mode=True, demo_access_token="", expose_diagnostics=False))
    with pytest.raises(ValueError):
        validate_runtime_security(Settings(protected_demo_mode=True, demo_access_token="secret-123", expose_diagnostics=True))
    with pytest.raises(ValueError):
        validate_runtime_security(Settings(env="production", expose_diagnostics=True))
    validate_runtime_security(Settings(protected_demo_mode=True, demo_access_token="secret-123", expose_diagnostics=False))

    fake_dist = tmp_path / "frontend" / "dist"
    (fake_dist / "assets").mkdir(parents=True)
    (fake_dist / "icons").mkdir(parents=True)
    (fake_dist / "index.html").write_text("<html><body>PWA</body></html>", encoding="utf-8")
    (fake_dist / "favicon.ico").write_bytes(b"\x00\x00\x01\x00")
    (fake_dist / "manifest.webmanifest").write_text('{"name":"AutoCore"}', encoding="utf-8")
    (fake_dist / "sw.js").write_text("self.addEventListener('fetch',()=>{});", encoding="utf-8")
    (fake_dist / "icons" / "icon-192.png").write_bytes(b"PNG")
    (fake_dist / "icons" / "icon-512.png").write_bytes(b"PNG")
    (fake_dist / "icons" / "icon.svg").write_text("<svg/>", encoding="utf-8")
    (fake_dist / "icons" / "other.png").write_bytes(b"SECRET")
    (fake_dist / "assets" / "app.js").write_text("console.log('ok');", encoding="utf-8")

    db_url = f"sqlite:///{(tmp_path / 'pwa_allowlist.db').as_posix()}"
    settings = Settings(
        database_url=db_url,
        llm_provider="disabled",
        stt_enabled=False,
        expose_diagnostics=False,
        protected_demo_mode=True,
        demo_access_token="pwa-token-secret",
        rate_limit_per_minute=500,
    )
    init_engine(db_url)
    run_alembic_migrations(db_url)

    fake_backend_app = tmp_path / "backend" / "app" / "main.py"
    fake_backend_app.parent.mkdir(parents=True)
    fake_backend_app.write_text("", encoding="utf-8")
    monkeypatch.setattr(main_mod, "__file__", str(fake_backend_app))
    monkeypatch.setattr(main_mod, "run_alembic_migrations", lambda *_a, **_kw: None)

    try:
        app = main_mod.create_app(settings)
        with TestClient(app) as client:
            for pub in (
                "/",
                "/index.html",
                "/favicon.ico",
                "/manifest.webmanifest",
                "/sw.js",
                "/icons/icon-192.png",
                "/icons/icon-512.png",
                "/icons/icon.svg",
                "/assets/app.js",
            ):
                assert client.get(pub).status_code == 200, f"Expected 200 for {pub}"

            # Protected endpoints & non-allowlisted paths remain 401
            for priv in (
                "/icons/other.png",
                "/assets/",
                "/export/bundle",
                "/api/v1/capabilities",
                "/api/v1/export/bundle",
                "/api/v1/calendar/events/evt_1/ics",
                "/assets/%2e%2e/api/v1/capabilities",
                "/assets/%252e%252e/manifest.webmanifest",
                "/assets/..\\..\\secret",
                "/assets/calendar.ics",
            ):
                assert client.get(priv).status_code == 401, f"Expected 401 for {priv}"

            for diag in ("/docs", "/redoc", "/openapi.json", "/harness", "/harness/harness.js"):
                assert client.get(diag).status_code == 404

        # Direct unit check of traversal normalization on _is_public_when_protected
        mw = OriginAndRateLimitMiddleware(app, settings, has_frontend_dist=True)
        assert mw._is_public_when_protected("GET", "/assets/../api/v1/capabilities") is False
        assert mw._is_public_when_protected("GET", "/assets/%2e%2e/index.html") is False
        assert mw._is_public_when_protected("GET", "//assets/app.js") is False
        assert mw._is_public_when_protected("POST", "/manifest.webmanifest") is False
    finally:
        dispose_engine()


# ---------------------------------------------------------------------------
# 4. Retrieval Pre-Limit Filtering & Accurate Summaries
# ---------------------------------------------------------------------------


def test_retrieval_pre_limit_sql_filtering_and_bilingual_summaries(tmp_path: Path):
    db_url = f"sqlite:///{(tmp_path / 'retrieval_aegis.db').as_posix()}"
    command.upgrade(_alembic_cfg(db_url), "head")
    engine, SessionLocal = _make_session_factory(db_url)
    ref_now = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)

    try:
        with SessionLocal() as db:
            with transactional_session(db):
                # Seed 15 pending tasks + 10 completed tasks + 2 cancelled tasks
                for idx in range(15):
                    db.add(
                        TaskItem(
                            title=f"Pending Task {idx:02d}",
                            due_at_utc=ref_now + timedelta(hours=idx + 1),
                            status="pending",
                        )
                    )
                for idx in range(10):
                    db.add(
                        TaskItem(
                            title=f"Completed Task {idx:02d}",
                            due_at_utc=ref_now - timedelta(hours=idx + 1),
                            status="completed",
                            completed_at=ref_now - timedelta(minutes=idx + 1),
                        )
                    )
                db.add(TaskItem(title="Cancelled Task", status="cancelled"))

                # Seed drafts across channels exceeding limit
                for idx in range(6):
                    db.add(
                        CommunicationDraft(
                            channel="whatsapp",
                            recipient_name=f"WA User {idx}",
                            recipient_address=f"+9198000001{idx:02d}",
                            body="Hello",
                        )
                    )
                for idx in range(7):
                    db.add(
                        CommunicationDraft(
                            channel="email",
                            recipient_name=f"Email User {idx}",
                            recipient_address=f"user{idx}@example.com",
                            subject="Update",
                            body="Email body",
                        )
                    )
                db.flush()

            # Pre-limit status_filter="completed" with limit=5 must return 5 completed (not 0 after limiting 15 pending!)
            res = query_personal_data(
                db,
                "tasks",
                date_scope="all",
                status_filter="completed",
                limit=5,
                reference_now_utc=ref_now,
            )
            assert res["total_count"] == 10
            assert res["returned_count"] == 5
            assert res["has_more"] is True
            assert len(res["items"]) == 5
            assert all(item["status"] == "completed" for item in res["items"])
            assert "Showing 5 of 10 matching tasks" in res["summary_en"]
            assert "कुल 10 में से 5 कार्य" in res["summary_hi"]

            # Pre-limit channel_filter="email" with limit=4
            res_email = query_personal_data(
                db,
                "drafts",
                date_scope="recent",
                channel_filter="email",
                limit=4,
                reference_now_utc=ref_now,
            )
            assert res_email["total_count"] == 7
            assert res_email["returned_count"] == 4
            assert res_email["has_more"] is True
            assert all(item["channel"] == "email" for item in res_email["items"])
            assert "Showing 4 of 7 matching communication drafts" in res_email["summary_en"]

            # Explicit status_filter="cancelled" surfaces cancelled items
            res_cancelled = query_personal_data(
                db,
                "tasks",
                date_scope="all",
                status_filter="cancelled",
                reference_now_utc=ref_now,
            )
            assert res_cancelled["total_count"] == 1
            assert res_cancelled["returned_count"] == 1
            assert res_cancelled["has_more"] is False
            assert res_cancelled["items"][0]["title"] == "Cancelled Task"
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# 5. Strict Undo Target Filtering
# ---------------------------------------------------------------------------


def test_undo_strict_filtering_never_falls_back_to_unrelated_candidates(tmp_path: Path):
    candidates = [
        {"action_id": "a1", "target_type": "task", "target_title": "Buy groceries", "human_title": "Create task: Buy groceries"},
        {"action_id": "a2", "target_type": "reminder", "target_title": "Take pill", "human_title": "Create reminder: Take pill"},
    ]
    assert [c["action_id"] for c in filter_undo_candidates(candidates, target_type="task")] == ["a1"]
    assert filter_undo_candidates(candidates, target_type="calendar_event") == []
    assert filter_undo_candidates(candidates, entity_query="dentist") == []
    assert [c["action_id"] for c in filter_undo_candidates(candidates, target_type="last_action")] == ["a1", "a2"]

    db_url = f"sqlite:///{(tmp_path / 'undo_filter.db').as_posix()}"
    command.upgrade(_alembic_cfg(db_url), "head")
    engine, SessionLocal = _make_session_factory(db_url)
    try:
        with SessionLocal() as db:
            with transactional_session(db):
                sess = ConversationSession(title="Undo Filter")
                db.add(sess)
                db.flush()
                plan = Plan(session_id=sess.id, source_transcript="add task buy milk", status="completed")
                db.add(plan)
                db.flush()
                task = TaskItem(title="Buy milk", status="pending")
                db.add(task)
                db.flush()
                params = {"action_type": ActionType.TASK_CREATE.value, "title": "Buy milk"}
                act = ActionRecord(
                    plan_id=plan.id,
                    plan_version=1,
                    action_type=ActionType.TASK_CREATE.value,
                    execution_order=0,
                    params_json='{"action_type":"task_create","title":"Buy milk"}',
                    params_hash=compute_params_hash(ActionType.TASK_CREATE.value, params),
                    required_capability="tasks",
                    required_permission="write_tasks",
                    requires_confirmation=True,
                    risk_level="low",
                    status=ActionStatus.COMPLETED.value,
                    idempotency_key="undo_filter_act_1",
                    external_ref=task.id,
                    human_title="Create task: Buy milk",
                    human_description="Create task Buy milk",
                )
                db.add(act)
                db.flush()

            assert len(list_eligible_undo_targets(db, target_type="task", entity_query="milk")) == 1
            assert list_eligible_undo_targets(db, target_type="calendar_event") == []
            assert list_eligible_undo_targets(db, entity_query="nonexistent") == []
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# 6. Import Validation, Strict Booleans, Depth, Timezone, FK & Preview Binding
# ---------------------------------------------------------------------------


def test_portability_strict_booleans_depth_timezone_relationships_and_preview_hash(tmp_path: Path):
    # parse_strict_bool rejects string "false"/"true", ints 1/0, None
    assert parse_strict_bool(True, "replace_existing") is True
    assert parse_strict_bool(False, "replace_existing") is False
    for bad_bool in ("false", "true", "0", "1", 1, 0, None, []):
        with pytest.raises(ValidationDomainError):
            parse_strict_bool(bad_bool, "replace_existing")

    db_url = f"sqlite:///{(tmp_path / 'portability_aegis.db').as_posix()}"
    command.upgrade(_alembic_cfg(db_url), "head")
    engine, SessionLocal = _make_session_factory(db_url)
    try:
        with SessionLocal() as db:
            # 1. String "false" inside bundle booleans is strictly rejected
            with pytest.raises(ValidationDomainError):
                preview_import_json(
                    db,
                    {
                        "schema_version": "1.0",
                        "preferences": {"tts_enabled": "false"},
                    },
                )
            with pytest.raises(ValidationDomainError):
                preview_import_json(
                    db,
                    {
                        "schema_version": "1.0",
                        "contacts": [{"name": "Aman", "is_demo": "false"}],
                    },
                )

            # 2. Nesting depth limit (> MAX_IMPORT_DEPTH) rejected
            deep: dict = {"leaf": 1}
            for _ in range(MAX_IMPORT_DEPTH + 2):
                deep = {"nested": deep}
            with pytest.raises(ValidationDomainError) as depth_err:
                preview_import_json(db, {"schema_version": "1.0", "extra": deep})
            assert "nesting depth" in depth_err.value.message.lower()

            # 3. Entity limit (> MAX_IMPORT_ENTITIES) rejected
            with pytest.raises(ValidationDomainError) as limit_err:
                preview_import_json(
                    db,
                    {
                        "schema_version": "1.0",
                        "tasks": [{"title": f"T{i}"} for i in range(MAX_IMPORT_ENTITIES + 1)],
                    },
                )
            assert "maximum entity limit" in limit_err.value.message.lower()

            # 4. Invalid timezone strictly rejected (no silent fallback)
            with pytest.raises(ValidationDomainError) as tz_err:
                preview_import_json(
                    db,
                    {
                        "schema_version": "1.0",
                        "tasks": [{"title": "Bad TZ", "timezone": "Mars/Olympus"}],
                    },
                )
            assert "timezone" in tz_err.value.message.lower()

            # 5. Dangling linked_event_id / linked_task_id rejected
            with pytest.raises(ValidationDomainError) as fk_err:
                preview_import_json(
                    db,
                    {
                        "schema_version": "1.0",
                        "reminders": [
                            {
                                "title": "Orphan reminder",
                                "remind_at_utc": "2026-12-20T10:00:00Z",
                                "linked_event_id": "evt_does_not_exist",
                            }
                        ],
                    },
                )
            assert "linked_event_id" in fk_err.value.message

            with pytest.raises(ValidationDomainError) as fk_task_err:
                preview_import_json(
                    db,
                    {
                        "schema_version": "1.0",
                        "reminders": [
                            {
                                "title": "Orphan task reminder",
                                "remind_at_utc": "2026-12-20T10:00:00Z",
                                "linked_task_id": "tsk_does_not_exist",
                            }
                        ],
                    },
                )
            assert "linked_task_id" in fk_task_err.value.message

            # 6. Valid bundle preview_hash binding
            valid_bundle = {
                "schema_version": "1.0",
                "tasks": [{"id": "tsk_bundle_1", "title": "Prepare slides", "timezone": "Asia/Kolkata"}],
                "reminders": [
                    {
                        "title": "Remind slides",
                        "remind_at_utc": "2026-12-20T09:00:00Z",
                        "linked_task_id": "tsk_bundle_1",
                        "timezone": "Asia/Kolkata",
                    }
                ],
            }
            preview = preview_import_json(db, valid_bundle)
            assert preview["valid"] is True
            assert len(preview["preview_hash"]) == 64

            # Tampered bundle fails expected_preview_hash verification
            tampered = dict(valid_bundle)
            tampered["tasks"] = [{"id": "tsk_bundle_1", "title": "Tampered slides", "timezone": "Asia/Kolkata"}]
            with pytest.raises(ValidationDomainError) as hash_err:
                apply_import_json(db, tampered, expected_preview_hash=preview["preview_hash"])
            assert "preview_hash" in hash_err.value.message

            # Exact preview_hash succeeds
            applied = apply_import_json(db, valid_bundle, expected_preview_hash=preview["preview_hash"])
            assert applied["preview_hash"] == preview["preview_hash"]
            assert applied["created"]["tasks"] == 1
            assert applied["created"]["reminders"] == 1
            assert db.scalar(select(TaskItem)) is not None
    finally:
        engine.dispose()

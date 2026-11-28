from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import io
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace

import av
from fastapi.testclient import TestClient
import httpx
import numpy as np
import pytest

from app.core.config import Settings
from app.core.security import (
    DEMO_SESSION_COOKIE_NAME,
    DemoSessionManager,
    is_safe_local_or_https_url,
)
from app.main import create_app, run_alembic_migrations
from app.persistence.database import init_engine
from app.speech.engine import (
    AudioDurationExceededError,
    SpeechService,
    _decode_audio_16k_mono,
    sweep_orphaned_stt_temp_files,
)


def _make_test_app(tmp_path: Path, name: str = "sec.db", **kwargs):
    db_path = tmp_path / name
    db_url = f"sqlite:///{db_path.as_posix()}"
    defaults = {
        "database_url": db_url,
        "llm_provider": "disabled",
        "stt_enabled": False,
        "rate_limit_per_minute": 200,
    }
    defaults.update(kwargs)
    settings = Settings(**defaults)
    init_engine(db_url)
    run_alembic_migrations(db_url)
    return create_app(settings), settings


def _make_compressed_ogg_bytes(duration_seconds: float, sample_rate: int = 16000) -> bytes:
    """Create a real compressed OGG/Vorbis (or Opus) audio payload in memory via PyAV."""
    buf = io.BytesIO()
    with av.open(buf, mode="w", format="ogg") as container:
        codec_name = "libvorbis"
        try:
            stream = container.add_stream(codec_name, rate=sample_rate)
        except Exception:
            stream = container.add_stream("libopus", rate=48000)
            sample_rate = 48000
        stream.layout = "mono"
        total_samples = int(duration_seconds * sample_rate)
        chunk_size = 1024
        pts = 0
        while pts < total_samples:
            n = min(chunk_size, total_samples - pts)
            samples = np.zeros((1, n), dtype=np.float32)
            frame = av.AudioFrame.from_ndarray(samples, format="fltp", layout="mono")
            frame.sample_rate = sample_rate
            frame.pts = pts
            pts += n
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)
    return buf.getvalue()


def test_diagnostics_disabled_returns_404_and_minimal_health(tmp_path: Path):
    app, _ = _make_test_app(tmp_path, "diag_off.db", expose_diagnostics=False)
    with TestClient(app) as client:
        for path in ("/docs", "/redoc", "/openapi.json", "/harness", "/harness/harness.js"):
            res = client.get(path)
            assert res.status_code == 404, f"{path} unexpectedly returned {res.status_code}"

        health = client.get("/api/v1/health")
        assert health.status_code == 200
        assert set(health.json().keys()) == {"status", "app", "version"}

        ready = client.get("/api/v1/ready")
        assert ready.status_code == 200
        assert set(ready.json().keys()) == {"status", "database"}


def test_diagnostics_enabled_and_harness_csp_compliance(tmp_path: Path):
    app, _ = _make_test_app(tmp_path, "diag_on.db", expose_diagnostics=True)
    with TestClient(app) as client:
        assert client.get("/docs").status_code == 200
        assert client.get("/redoc").status_code == 200
        assert client.get("/openapi.json").status_code == 200

        harness = client.get("/harness")
        assert harness.status_code == 200
        html = harness.text
        assert "script-src 'self'" in harness.headers.get("Content-Security-Policy", "")
        assert harness.headers.get("X-Content-Type-Options") == "nosniff"
        assert harness.headers.get("X-Frame-Options") == "DENY"
        assert '<script src="/harness/harness.js" defer></script>' in html
        assert "<script>" not in html.lower()
        assert "onclick=" not in html.lower()
        assert "onload=" not in html.lower()

        js = client.get("/harness/harness.js")
        assert js.status_code == 200
        assert "javascript" in js.headers.get("content-type", "").lower()
        assert ".innerHTML" not in js.text


def test_security_headers_present_on_early_401_403_429_and_cors_preflight(tmp_path: Path):
    app, _ = _make_test_app(
        tmp_path,
        "headers_outer.db",
        demo_access_token="secret-demo-token",
        rate_limit_per_minute=2,
    )
    with TestClient(app) as client:
        # 401 UNAUTHENTICATED
        r401 = client.get("/api/v1/capabilities")
        assert r401.status_code == 401
        assert "default-src 'self'" in r401.headers.get("Content-Security-Policy", "")
        assert r401.headers.get("X-Frame-Options") == "DENY"
        assert r401.headers.get("X-Content-Type-Options") == "nosniff"

        # 403 HOST_FORBIDDEN
        r403_host = client.get("/api/v1/health", headers={"Host": "evil.example:8000"})
        assert r403_host.status_code == 403
        assert "default-src 'self'" in r403_host.headers.get("Content-Security-Policy", "")

        # 403 ORIGIN_FORBIDDEN
        r403_orig = client.get("/api/v1/auth/session", headers={"Origin": "https://evil.example"})
        assert r403_orig.status_code == 403
        assert r403_orig.headers.get("X-Frame-Options") == "DENY"

        # CORS preflight allows Authorization, X-AutoCore-Demo-Token, Content-Type
        preflight = client.options(
            "/api/v1/commands/interpret",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Authorization, X-AutoCore-Demo-Token, Content-Type",
            },
        )
        assert preflight.status_code == 200
        allow_headers = preflight.headers.get("Access-Control-Allow-Headers", "").lower()
        assert "authorization" in allow_headers
        assert "x-autocore-demo-token" in allow_headers
        assert "content-type" in allow_headers
        assert preflight.headers.get("Access-Control-Allow-Credentials") == "true"

        # 429 RATE_LIMITED (health/ready don't count; r401 used 1 of 2, next /auth/session uses 2nd, 3rd hits 429)
        assert client.get("/api/v1/auth/session").status_code == 200
        r429 = client.get("/api/v1/auth/session")
        assert r429.status_code == 429
        assert r429.headers.get("X-Content-Type-Options") == "nosniff"
        assert "default-src 'self'" in r429.headers.get("Content-Security-Policy", "")


def test_open_mode_auth_session_has_zero_friction(tmp_path: Path):
    app, _ = _make_test_app(tmp_path, "open_mode.db", demo_access_token="")
    with TestClient(app) as client:
        sess = client.get("/api/v1/auth/session")
        assert sess.status_code == 200
        assert sess.json() == {"auth_required": False, "authenticated": True, "mode": "open"}
        assert client.get("/api/v1/capabilities").status_code == 200


def test_protected_demo_cookie_session_lifecycle_ics_speech_and_csrf(tmp_path: Path):
    token = "autocore-super-secret-demo-token-2026"
    app, _ = _make_test_app(
        tmp_path,
        "cookie_auth.db",
        demo_access_token=token,
        expose_diagnostics=True,
        demo_auth_rate_limit_per_minute=20,
    )
    with TestClient(app) as client:
        # Unauthenticated probe works; capabilities & diagnostics require auth
        probe = client.get("/api/v1/auth/session")
        assert probe.status_code == 200
        assert probe.json() == {"auth_required": True, "authenticated": False, "mode": "demo_protected"}
        assert client.get("/api/v1/capabilities").status_code == 401
        for diag in ("/docs", "/redoc", "/openapi.json", "/harness", "/harness/harness.js"):
            assert client.get(diag).status_code == 401

        # Wrong token fails with 401 and sets no session cookie
        bad_login = client.post("/api/v1/auth/session", json={"token": "wrong-token"})
        assert bad_login.status_code == 401
        assert bad_login.json()["error"]["code"] == "UNAUTHENTICATED"
        assert DEMO_SESSION_COOKIE_NAME not in bad_login.cookies

        # Successful login issues signed opaque HttpOnly SameSite=Lax cookie without raw secret
        good_login = client.post("/api/v1/auth/session", json={"token": token})
        assert good_login.status_code == 200
        assert good_login.json() == {"auth_required": True, "authenticated": True, "mode": "demo_protected"}
        cookie_val = good_login.cookies.get(DEMO_SESSION_COOKIE_NAME)
        assert cookie_val
        assert token not in cookie_val
        set_cookie_hdr = good_login.headers.get("set-cookie", "").lower()
        assert "httponly" in set_cookie_hdr
        assert "samesite=lax" in set_cookie_hdr
        assert "path=/" in set_cookie_hdr
        assert "secure" not in set_cookie_hdr  # HTTP localhost must allow storing cookie

        # Session cookie unlocks capabilities, diagnostics, plan/ICS download, and speech upload
        assert client.get("/api/v1/auth/session").json()["authenticated"] is True
        assert client.get("/api/v1/capabilities").status_code == 200
        assert client.get("/docs").status_code == 200
        assert client.get("/harness").status_code == 200

        interp = client.post(
            "/api/v1/commands/interpret",
            json={"text": "Tomorrow 10 AM dentist appointment"},
        )
        assert interp.status_code == 200
        plan_id = interp.json()["plan"]["id"]
        assert client.post(f"/api/v1/plans/{plan_id}/approve", json={"plan_version": 1, "decision": "approved"}).status_code == 200
        exec_res = client.post(f"/api/v1/plans/{plan_id}/execute", json={"plan_version": 1})
        assert exec_res.status_code == 200
        event_id = client.get("/api/v1/calendar/events").json()[0]["id"]
        ics = client.get(f"/api/v1/calendar/events/{event_id}/ics")
        assert ics.status_code == 200
        assert "BEGIN:VCALENDAR" in ics.text

        stt = client.post(
            "/api/v1/speech/transcribe",
            headers={"Content-Type": "audio/wav"},
            content=b"RIFF\x00\x00\x00\x00WAVEfmt " + b"\x00" * 100,
        )
        assert stt.status_code == 200
        assert stt.json()["status"] == "model_unavailable"

        # Cross-site mutating request with valid cookie must still be blocked by CSRF check
        csrf_res = client.post(
            "/api/v1/contacts",
            headers={"Sec-Fetch-Site": "cross-site"},
            json={"name": "Attacker"},
        )
        assert csrf_res.status_code == 403
        assert csrf_res.json()["error"]["code"] == "CSRF_FORBIDDEN"

        # Invalid explicit Bearer header must fail closed even when session cookie is present
        bad_hdr = client.get("/api/v1/capabilities", headers={"Authorization": "Bearer wrong"})
        assert bad_hdr.status_code == 401

        # X-AutoCore-Demo-Token header works too
        assert client.get("/api/v1/capabilities", headers={"X-AutoCore-Demo-Token": token}).status_code == 200

        # Logout revokes session server-side and clears cookie
        logout = client.post("/api/v1/auth/logout")
        assert logout.status_code == 200
        assert logout.json() == {"auth_required": True, "authenticated": False, "mode": "demo_protected"}
        assert client.get("/api/v1/capabilities").status_code == 401

        # Replaying captured old cookie must fail with 401!
        with TestClient(app) as replay_client:
            replay_client.cookies.set(DEMO_SESSION_COOKIE_NAME, cookie_val)
            replay = replay_client.get("/api/v1/capabilities")
            assert replay.status_code == 401


def test_auth_session_https_secure_flag_expiry_and_brute_force_rate_limit(tmp_path: Path):
    token = "bruteforce-test-token"
    app, _ = _make_test_app(
        tmp_path,
        "auth_limits.db",
        demo_access_token=token,
        trusted_proxy_headers=True,
        demo_auth_rate_limit_per_minute=3,
        rate_limit_per_minute=200,
    )
    # Unit check expiry and tampering on DemoSessionManager
    mgr = DemoSessionManager(token, ttl_seconds=60)
    cookie_val, _, exp = mgr.create_session_cookie(now=1000)
    assert mgr.verify_session_cookie(cookie_val, now=1059)[0] is True
    assert mgr.verify_session_cookie(cookie_val, now=exp)[0] is False
    assert mgr.verify_session_cookie(cookie_val + "tamper", now=1010)[0] is False

    with TestClient(app) as client:
        # Trusted HTTPS proxy sets Secure cookie flag
        res = client.post(
            "/api/v1/auth/session",
            headers={"X-Forwarded-Proto": "https"},
            json={"token": token},
        )
        assert res.status_code == 200
        assert "secure" in res.headers.get("set-cookie", "").lower()

        # Brute-force attempts hit strict auth rate limit (2 left out of 3)
        assert client.post("/api/v1/auth/session", json={"token": "bad1"}).status_code == 401
        assert client.post("/api/v1/auth/session", json={"token": "bad2"}).status_code == 401
        r429 = client.post("/api/v1/auth/session", json={"token": "bad3"})
        assert r429.status_code == 429
        assert r429.json()["error"]["code"] == "RATE_LIMITED"
        assert r429.headers.get("Retry-After") == "60"


def test_public_spa_shell_when_frontend_dist_present_and_diag_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import app.main as main_mod

    fake_dist = tmp_path / "frontend" / "dist"
    (fake_dist / "assets").mkdir(parents=True)
    (fake_dist / "index.html").write_text("<html><body>SPA Shell</body></html>", encoding="utf-8")
    (fake_dist / "assets" / "app.js").write_text("console.log('ok');", encoding="utf-8")

    db_url = f"sqlite:///{(tmp_path / 'spa.db').as_posix()}"
    settings = Settings(
        database_url=db_url,
        llm_provider="disabled",
        stt_enabled=False,
        expose_diagnostics=False,
        demo_access_token="spa-secret-token",
    )
    init_engine(db_url)
    run_alembic_migrations(db_url)

    # Point main.__file__ parents[2] at tmp_path via Path patching on static_dir resolution
    orig_create_app = main_mod.create_app
    fake_backend_app = tmp_path / "backend" / "app" / "main.py"
    fake_backend_app.parent.mkdir(parents=True)
    fake_backend_app.write_text("", encoding="utf-8")
    monkeypatch.setattr(main_mod, "__file__", str(fake_backend_app))
    monkeypatch.setattr(main_mod, "run_alembic_migrations", lambda *_a, **_kw: None)
    app = orig_create_app(settings)

    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        assert "SPA Shell" in client.get("/").text
        assert client.get("/assets/app.js").status_code == 200
        assert client.get("/api/v1/capabilities").status_code == 401
        for diag in ("/docs", "/redoc", "/openapi.json", "/harness", "/harness/harness.js"):
            assert client.get(diag).status_code == 404


def test_trusted_proxy_headers_production_host_and_shortened_ipv4_ssrf(tmp_path: Path):
    # Shortened/obfuscated IPv4 SSRF checks
    for bad_url in (
        "https://127.1/",
        "https://127.0.1/",
        "https://10.1/",
        "https://0x7f.1/",
        "https://0177.0.0.1/",
        "https://2130706433/",
    ):
        assert is_safe_local_or_https_url(bad_url) is False, f"{bad_url} should be blocked"
    assert is_safe_local_or_https_url("https://8.8.8.8/") is True

    # Production mode blocks testserver/backend and empty Host header
    prod_app, _ = _make_test_app(
        tmp_path,
        "prod_host.db",
        env="production",
        expose_diagnostics=False,
    )
    with TestClient(prod_app) as client:
        assert client.get("/api/v1/health").status_code == 403  # default Host: testserver blocked in prod
        assert client.get("/api/v1/health", headers={"Host": ""}).status_code == 403
        assert client.get("/api/v1/health", headers={"Host": "backend:8000"}).status_code == 403
        assert client.get("/api/v1/health", headers={"Host": "localhost:8000"}).status_code == 200

    # Spoofed X-Forwarded-For must be ignored when immediate TCP peer is an untrusted public IP
    async def _check_proxy_spoof():
        app, _ = _make_test_app(
            tmp_path,
            "proxy_spoof.db",
            trusted_proxy_headers=True,
            rate_limit_per_minute=2,
        )
        # Use globally routable public IP (93.184.216.34) — Python ipaddress treats RFC5737 TEST-NET as private
        transport = httpx.ASGITransport(app=app, client=("93.184.216.34", 54321))
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as ac:
            r1 = await ac.get("/api/v1/auth/session", headers={"X-Forwarded-For": "203.0.113.1"})
            r2 = await ac.get("/api/v1/auth/session", headers={"X-Forwarded-For": "203.0.113.2"})
            r3 = await ac.get("/api/v1/auth/session", headers={"X-Forwarded-For": "203.0.113.3"})
            assert r1.status_code == 200
            assert r2.status_code == 200
            assert r3.status_code == 429  # Same public peer bucket, spoofed XFF ignored!

        # Trusted loopback proxy peer CAN forward distinct client IPs
        app2, _ = _make_test_app(
            tmp_path,
            "proxy_trusted.db",
            trusted_proxy_headers=True,
            rate_limit_per_minute=2,
        )
        transport2 = httpx.ASGITransport(app=app2, client=("127.0.0.1", 54321))
        async with httpx.AsyncClient(transport=transport2, base_url="http://localhost") as ac2:
            r1 = await ac2.get("/api/v1/auth/session", headers={"X-Forwarded-For": "203.0.113.1"})
            r2 = await ac2.get("/api/v1/auth/session", headers={"X-Forwarded-For": "203.0.113.2"})
            r3 = await ac2.get("/api/v1/auth/session", headers={"X-Forwarded-For": "203.0.113.3"})
            assert r1.status_code == 200
            assert r2.status_code == 200
            assert r3.status_code == 200

    asyncio.run(_check_proxy_spoof())


def test_audio_validation_chunked_caps_duration_bomb_and_temp_cleanup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    app, settings = _make_test_app(
        tmp_path,
        "speech_limits.db",
        stt_enabled=True,
        max_audio_bytes=128 * 1024,
        max_audio_seconds=2,
        stt_max_upload_parts=3,
    )

    with TestClient(app) as client:
        # Empty / tiny payload
        empty_res = client.post("/api/v1/speech/transcribe", headers={"Content-Type": "audio/wav"}, content=b"RIFF1234")
        assert empty_res.status_code == 200
        assert empty_res.json()["status"] == "no_speech_detected"

        # Corrupted / non-audio bytes
        bad_res = client.post(
            "/api/v1/speech/transcribe",
            headers={"Content-Type": "audio/wav"},
            content=b"#!/bin/sh\nrm -rf /\n" + b"x" * 100,
        )
        assert bad_res.status_code == 200
        assert bad_res.json()["status"] == "transcription_failed"

        # Oversized raw chunked upload without Content-Length (generator stream)
        def _big_stream():
            for _ in range(10):
                yield b"A" * 32768

        big_raw = client.post(
            "/api/v1/speech/transcribe",
            headers={"Content-Type": "audio/wav"},
            content=_big_stream(),
        )
        assert big_raw.status_code == 200
        assert big_raw.json()["status"] == "transcription_failed"
        assert "limit" in big_raw.json()["message"].lower()

        # Oversized multipart upload exceeding stt_max_upload_parts
        parts_payload = (
            b"--b1\r\nContent-Disposition: form-data; name=\"p1\"\r\n\r\n1\r\n"
            b"--b1\r\nContent-Disposition: form-data; name=\"p2\"\r\n\r\n2\r\n"
            b"--b1\r\nContent-Disposition: form-data; name=\"p3\"\r\n\r\n3\r\n"
            b"--b1\r\nContent-Disposition: form-data; name=\"p4\"\r\n\r\n4\r\n"
            b"--b1--\r\n"
        )
        many_parts = client.post(
            "/api/v1/speech/transcribe",
            headers={"Content-Type": "multipart/form-data; boundary=b1"},
            content=parts_payload,
        )
        assert many_parts.status_code == 200
        assert many_parts.json()["status"] == "transcription_failed"

    # Incremental PyAV duration-bomb protection: 5s compressed OGG (<20KB) with max_audio_seconds=2
    ogg_5s = _make_compressed_ogg_bytes(5.0)
    assert len(ogg_5s) < 64 * 1024
    ogg_tmp = tmp_path / "bomb.ogg"
    ogg_tmp.write_bytes(ogg_5s)
    with pytest.raises(AudioDurationExceededError):
        _decode_audio_16k_mono(str(ogg_tmp), max_audio_seconds=2)

    # Full SpeechService.transcribe_bytes with mocked Whisper model rejects 5s OGG and cleans up temp files
    svc = SpeechService(
        Settings(
            database_url=settings.database_url,
            stt_enabled=True,
            max_audio_seconds=2,
            max_audio_bytes=128 * 1024,
        )
    )
    fake_model = SimpleNamespace(
        transcribe=lambda *a, **kw: ([SimpleNamespace(text="hello")], SimpleNamespace(language="en"))
    )
    svc._model = fake_model
    svc._state = "ready"
    monkeypatch.setattr(svc, "ensure_loaded", lambda allow_download=False: True)

    before_tmp = set(Path(tempfile.gettempdir()).glob("autocore_stt_*"))
    bomb_res = svc.transcribe_bytes(ogg_5s)
    assert bomb_res.status == "transcription_failed"
    assert "exceeds maximum duration of 2 seconds" in bomb_res.message

    # Truncated OGG fails gracefully and cleans up temp file
    trunc_res = svc.transcribe_bytes(ogg_5s[:80])
    assert trunc_res.status == "transcription_failed"
    after_tmp = set(Path(tempfile.gettempdir()).glob("autocore_stt_*"))
    assert after_tmp <= before_tmp

    # Orphaned autocore_stt_* files are swept cleanly on startup
    orphan = Path(tempfile.gettempdir()) / "autocore_stt_orphan_test.wav"
    orphan.write_bytes(b"stale")
    assert sweep_orphaned_stt_temp_files() >= 1
    assert not orphan.exists()
    svc.shutdown()


def test_speech_concurrency_busy_and_event_loop_responsiveness(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from app.speech import engine as speech_engine

    # Use isolated SpeechService with max_concurrent=1 so TestClient uses bounded worker
    svc = SpeechService(
        Settings(
            database_url=f"sqlite:///{(tmp_path / 'busy.db').as_posix()}",
            stt_enabled=True,
            stt_max_concurrent_transcriptions=1,
            stt_timeout_seconds=10.0,
        )
    )
    monkeypatch.setattr(speech_engine, "_speech_service", svc)

    entered = threading.Event()
    release = threading.Event()

    def _slow_transcribe(audio_bytes: bytes, language_hint: str | None = None):
        entered.set()
        release.wait(timeout=5.0)
        from app.schemas.api import TranscriptionResponse

        return TranscriptionResponse(
            status="transcription_successful",
            text="test",
            message="ok",
        )

    monkeypatch.setattr(svc, "transcribe_bytes", _slow_transcribe)

    app, _ = _make_test_app(
        tmp_path,
        "loop_resp.db",
        stt_enabled=True,
        stt_max_concurrent_transcriptions=1,
        stt_timeout_seconds=10.0,
    )

    try:
        with TestClient(app) as client:
            with ThreadPoolExecutor(max_workers=2) as pool:
                fut1 = pool.submit(
                    client.post,
                    "/api/v1/speech/transcribe",
                    headers={"Content-Type": "audio/wav"},
                    content=b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 100,
                )
                assert entered.wait(timeout=2.0)

                # While slow decode/transcribe runs in executor, /health must stay responsive
                t0 = time.perf_counter()
                h = client.get("/api/v1/health")
                elapsed = time.perf_counter() - t0
                assert h.status_code == 200
                assert elapsed < 0.5, f"/health blocked on speech worker: {elapsed:.2f}s"

                # Concurrent second transcription request must be rejected cleanly with 503 + Retry-After
                r_busy = client.post(
                    "/api/v1/speech/transcribe",
                    headers={"Content-Type": "audio/wav"},
                    content=b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 100,
                )
                assert r_busy.status_code == 503
                assert r_busy.headers.get("Retry-After") == "2"
                assert r_busy.json()["error"]["code"] == "STT_BUSY"

                release.set()
                r1 = fut1.result(timeout=5.0)
                assert r1.status_code == 200
                assert r1.json()["status"] == "transcription_successful"
    finally:
        release.set()
        svc.shutdown()
        monkeypatch.setattr(speech_engine, "_speech_service", None)


def test_utc_datetime_normalization_in_api_schemas_and_sqlite_responses(tmp_path: Path):
    from datetime import datetime, timedelta, timezone
    import json

    from app.schemas.api import (
        CalendarEventResponse,
        CommunicationDraftResponse,
        ContactResponse,
        ReminderResponse,
        TaskResponse,
    )

    naive = datetime(2026, 11, 28, 10, 0, 0)
    ist = timezone(timedelta(hours=5, minutes=30))
    aware_ist = datetime(2026, 11, 28, 15, 30, 0, tzinfo=ist)

    ev = CalendarEventResponse(
        id="evt_1",
        action_id="act_1",
        title="Checkup",
        start_at_utc=naive,
        end_at_utc=aware_ist,
        timezone="Asia/Kolkata",
        location=None,
        description=None,
        ics_uid="uid-1",
        created_at=naive,
    )
    assert ev.start_at_utc.tzinfo == timezone.utc
    assert ev.end_at_utc.tzinfo == timezone.utc
    assert ev.end_at_utc.hour == 10 and ev.end_at_utc.minute == 0
    ev_json = json.loads(ev.model_dump_json())
    assert ev_json["start_at_utc"].endswith("Z")
    assert ev_json["end_at_utc"] == "2026-11-28T10:00:00Z"

    rem = ReminderResponse(
        id="rem_1",
        action_id=None,
        plan_id=None,
        linked_event_id=None,
        linked_task_id=None,
        title="Pill",
        remind_at_utc=naive,
        timezone="Asia/Kolkata",
        offset_minutes=30,
        status="scheduled",
        delivered_at=None,
        created_at=naive,
    )
    assert rem.remind_at_utc.tzinfo == timezone.utc
    assert rem.delivered_at is None
    assert json.loads(rem.model_dump_json())["remind_at_utc"].endswith("Z")

    task = TaskResponse(
        id="t_1",
        action_id=None,
        plan_id=None,
        title="Task",
        description=None,
        due_at_utc=aware_ist,
        timezone="UTC",
        status="pending",
        completed_at=None,
        created_at=naive,
    )
    assert task.due_at_utc == datetime(2026, 11, 28, 10, 0, 0, tzinfo=timezone.utc)
    assert json.loads(task.model_dump_json())["created_at"].endswith("Z")

    contact = ContactResponse(
        id="c_1",
        name="Aman",
        phone_e164="+919800000001",
        email=None,
        relationship_label=None,
        aliases=[],
        is_demo=True,
        created_at=naive,
        updated_at=aware_ist,
    )
    assert contact.created_at.tzinfo == timezone.utc
    assert contact.updated_at.tzinfo == timezone.utc

    draft = CommunicationDraftResponse(
        id="d_1",
        action_id=None,
        channel="whatsapp",
        contact_id=None,
        recipient_name="Aman",
        recipient_address="+919800000001",
        subject=None,
        body="Hello",
        action_url=None,
        status="prepared",
        created_at=naive,
    )
    assert draft.created_at.tzinfo == timezone.utc

    # End-to-end SQLite round-trip: naive SQLite datetimes returned by API serialize with Z
    app, _ = _make_test_app(tmp_path, "utc_json.db")
    with TestClient(app) as client:
        p = client.post(
            "/api/v1/commands/interpret",
            json={"text": "Tomorrow 10 AM dentist appointment and remind me 30 minutes before and create task carry reports"},
        ).json()["plan"]
        assert p["created_at"].endswith("Z")
        assert p["actions"][0]["created_at"].endswith("Z")

        client.post(f"/api/v1/plans/{p['id']}/approve", json={"plan_version": 1, "decision": "approved"})
        client.post(f"/api/v1/plans/{p['id']}/execute", json={"plan_version": 1})

        events = client.get("/api/v1/calendar/events").json()
        assert len(events) == 1
        assert events[0]["start_at_utc"].endswith("Z")
        assert events[0]["end_at_utc"].endswith("Z")
        assert events[0]["created_at"].endswith("Z")

        reminders = client.get("/api/v1/reminders").json()
        assert len(reminders) == 1
        assert reminders[0]["remind_at_utc"].endswith("Z")
        assert reminders[0]["created_at"].endswith("Z")

        tasks = client.get("/api/v1/tasks").json()
        assert len(tasks) == 1
        assert tasks[0]["created_at"].endswith("Z")


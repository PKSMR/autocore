# Operation Omega — Security & Privacy Verification Report

**Branch:** `release/omega` (`cfbc541` -> `b4297ff`)

## 1. Security Controls Verified in Stage A–C
1. **Diagnostics Gating (`backend/app/main.py`, `backend/app/core/security.py`):**
   - When `AUTOCORE_EXPOSE_DIAGNOSTICS=false`, `FastAPI(...)` sets `docs_url=None, redoc_url=None, openapi_url=None`, and middleware blocks `/docs`, `/redoc`, `/openapi.json`, `/harness`, `/harness/*` with `404`.
   - `/api/v1/health` and `/api/v1/ready` return minimal status payloads without model paths or stack traces.
2. **Protected Demo Auth (`AUTOCORE_DEMO_ACCESS_TOKEN`):**
   - `GET /api/v1/auth/session` reports `{auth_required, authenticated, mode}`.
   - `POST /api/v1/auth/session` validates token using `hmac.compare_digest`, applies a dedicated per-IP brute-force limit (`demo_auth_rate_limit_per_minute=10`), and issues an `HttpOnly; SameSite=Lax; Path=/` (`Secure` on HTTPS) HMAC-signed cookie `autocore_demo_session` (`sid.exp.sig`, never storing the raw token).
   - `POST /api/v1/auth/logout` revokes `sid` in server-side `DemoSessionManager` and clears the cookie; replaying a logged-out cookie returns `401 UNAUTHENTICATED`.
   - When `demo_access_token` is set, all `/api/*` routes (including `/capabilities`, `/calendar/events/*/ics`, `/speech/transcribe`, and all Stage B endpoints) plus diagnostics require valid cookie or `Authorization: Bearer` / `X-AutoCore-Demo-Token`.
   - Localhost open mode (`AUTOCORE_DEMO_ACCESS_TOKEN` unset) preserves zero-login usability.
3. **Middleware, Headers, Host & Proxy Hardening:**
   - `SecurityHeadersMiddleware` is outermost so `401`/`403`/`429` responses also receive `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Permissions-Policy`.
   - `backend/app/harness/index.html` externalized all JS to `/harness/harness.js` and removed `innerHTML` usage (`script-src 'self'`).
   - `CORSMiddleware` sets `allow_credentials=bool(allow_origins)` and explicitly allows `Authorization`, `X-AutoCore-Demo-Token`, `Content-Type`, `Accept`.
   - `trusted_proxy_headers` only honors forwarded headers from loopback/private/`trusted_proxy_ips` peers; `environment == "production"` rejects empty `Host` and excludes `testserver`/`backend` from default allowed hosts; `_NON_STANDARD_IPV4_RE` blocks shortened IPv4 (`127.1`, `127.0.1`) in `llm_base_url`.
4. **Speech Upload, Decode & Temp Cleanup (`backend/app/speech/engine.py`, `router.py`):**
   - Streaming byte cap (`10 MB`) enforced before buffering/parsing for both `Content-Length` and chunked `multipart/form-data`, with `max_files=1`, `max_fields=stt_max_upload_parts`, and `UploadFile`/`FormData` closed in `finally`.
   - PyAV `_decode_audio_16k_mono` enforces `max_audio_seconds` (`60s`) frame-by-frame during decode to prevent compressed audio OOM bombs.
   - Decode + Whisper run in a bounded `ThreadPoolExecutor` (`stt_max_concurrent_transcriptions=1`) with non-blocking semaphore (`503 STT_BUSY` + `Retry-After: 2`) and timeout (`503 STT_TIMEOUT`). Startup sweeps orphaned `autocore_stt_*` files.
5. **Orchestration, Approval Binding & Data Portability:**
   - `has_valid_approval` checks `(plan_id, action_id, plan_version, params_hash)`.
   - `record_plan_approvals` refuses to overwrite `FAILED`/`BLOCKED`/`EXECUTING`/`COMPLETED`/`AWAITING_USER_ACTION`/`UNKNOWN_OUTCOME`/`CANCELLED` actions.
   - `execute_plan` uses 2-phase crash-safe commits with `db.begin_nested()` savepoints.
   - CSV export (`services/portability.py`) sanitizes formula-injection prefixes (`=`, `+`, `-`, `@`, `\t`, `\r`).

## 2. Dependency & Supply-Chain Audits
- **`pip check`:** `No broken requirements found.`
- **`pip-audit --progress-spinner off -r backend/requirements.txt`** (isolated temp venv): exit `0`, **`No known vulnerabilities found`**.
- **`npm audit` & `npm audit --omit=dev`** (`frontend/`): **`0` vulnerabilities**.

## 3. Honest Scope & Limitations
- AutoCore's default standalone deployment is single-user local storage without multi-tenant user accounts or per-user DB isolation.
- AutoCore has **not** undergone an external third-party penetration test.

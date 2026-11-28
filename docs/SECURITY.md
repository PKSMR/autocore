# AutoCore Security & Privacy Architecture

## Core Security Controls
1. **Separation of Interpretation and Authority:**
   - The LLM / parser proposes structured JSON only.
   - All action types are checked against an explicit allowlist (`ActionType` enum + `ConnectorRegistry`).
   - All parameters are validated against strict Pydantic schemas (`extra="forbid"`).
   - No shell execution, code execution, SQL execution, browser automation, or financial APIs exist in the codebase.
2. **Approval Binding & Optimistic Concurrency:**
   - Approvals bind to `(plan_id, plan_version, params_hash)` where `params_hash` is a canonical SHA-256 of the action parameters.
   - Any plan edit, clarification, or downstream dependency propagation increments `plan_version`, invalidates affected approvals, and rejects stale-version requests with HTTP `409 STALE_PLAN_VERSION`.
3. **Prompt Injection & Untrusted Data:**
   - External content and LLM responses are treated as untrusted data.
   - Malformed or disallowed LLM JSON is rejected by Pydantic and safely falls back to the deterministic parser.
   - Secrets, phone numbers, and email addresses are never included in LLM prompts.
4. **Web & Input Protections:**
   - Parameterized SQLAlchemy ORM queries prevent SQL injection.
   - Email subjects/recipients strip `\r`, `\n`, and `\x00` to prevent email-header injection.
   - Outbound LLM URLs are checked by `is_safe_local_or_https_url()` against private/link-local SSRF targets, non-decimal/shortened IPv4 notations (`0x...`, octal, integer, `127.1`), `[::ffff:127.0.0.1]`, and local DNS resolutions.
   - `OriginAndRateLimitMiddleware` blocks unauthorized cross-origin browser requests (`ORIGIN_FORBIDDEN`), blocks DNS rebinding via strict `Host` header allowlisting (including IPv6 `[::1]` and configured allowed origin hosts; `403 HOST_FORBIDDEN`, rejecting empty `Host` and `testserver`/`backend` when `AUTOCORE_ENV=production`), blocks browser cross-site fetch metadata (`Sec-Fetch-Site: cross-site` -> `403 CSRF_FORBIDDEN`), exempts read-only `/api/v1/health` and `/api/v1/ready` probes from user rate buckets, honors `AUTOCORE_TRUSTED_PROXY_HEADERS=true` only from loopback/private/`trusted_proxy_ips` peers, and enforces bounded-memory per-client sliding-window rate limits (`429 RATE_LIMITED`).
   - Protected Demo Auth (`AUTOCORE_DEMO_ACCESS_TOKEN`): `POST /api/v1/auth/session` validates tokens via `hmac.compare_digest` under a dedicated per-IP brute-force rate limit (`10/min`) and issues an `HttpOnly; SameSite=Lax; Path=/` (`Secure` on HTTPS) HMAC-signed cookie (`autocore_demo_session`, `sid.exp.sig`, never storing the raw token). `POST /api/v1/auth/logout` revokes `sid` server-side.
   - Diagnostics Gating: When `AUTOCORE_EXPOSE_DIAGNOSTICS=false`, `/docs`, `/redoc`, `/openapi.json`, `/harness`, and `/harness/*` are disabled (`404`). `/harness/harness.js` is externalized with zero inline `<script>` or `innerHTML` under `script-src 'self'`.
   - `/api/v1/speech/transcribe` enforces streaming `10 MB` upload byte caps before buffering/parsing, closes `UploadFile`/`FormData` in `finally`, enforces `max_audio_seconds` (`60s`) frame-by-frame during PyAV decode, rejects UTF-16 BOM (`FF FE` / `FE FF`) spoofing, and runs decode + Whisper on a bounded `ThreadPoolExecutor` (`503 STT_BUSY` / `STT_TIMEOUT`).
   - Conflicting or uncertain user instructions create `ClarificationRecord` items (`intent_confirmation` / `start_at_utc`) that block approval & execution until resolved.
   - `has_valid_approval` checks `(plan_id, action_id, plan_version, params_hash)`; `record_plan_approvals` refuses to reset `FAILED`/`BLOCKED`/`EXECUTING`/`COMPLETED`/`AWAITING_USER_ACTION`/`UNKNOWN_OUTCOME`/`CANCELLED` actions; `execute_plan` uses 2-phase crash-safe commits with `db.begin_nested()` savepoints; startup `reconcile_interrupted_executions` transitions crashed `executing` rows to `unknown_outcome`.
   - CSV export (`services/portability.py`) sanitizes spreadsheet formula-injection prefixes (`=`, `+`, `-`, `@`, `\t`, `\r`).
   - `scripts/setup_models.py` and `backend/Dockerfile.llm` verify immutable SHA-256 digests cleanly, discarding corrupt/interrupted `.part` files.
   - `SecurityHeadersMiddleware` runs outermost so even early `401`/`403`/`429` responses receive `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Permissions-Policy`.
   - Raw stack traces are never returned to API clients.
- **Dependency Vulnerability Hygiene:**
  - Frontend (`npm audit` and `npm audit --omit=dev`): `0` vulnerabilities.
  - Backend (`pip-audit --progress-spinner off -r backend/requirements.txt` in isolated temp venv, plus `pip check`): `0` known vulnerabilities.
5. **Privacy & Secrets:**
   - Zero secrets in code, `.env.example`, Docker images, or Git.
   - Raw microphone audio uploads are validated via magic bytes (`<= 10 MB`, `<= 60s`), written to a temporary file only if Whisper is active, and deleted immediately in `finally`.
   - `DELETE /api/v1/history` removes local plan/session records with an explicit notice that external actions are not reversed.

## Deployment Assumptions & Known Limitations
- **Default local single-user installation:** Binds to `127.0.0.1:8000` with no user login screen.
- **Before any public internet deployment:** Add user authentication, per-user tenant isolation on every database query, stricter reverse-proxy TLS/rate limiting, and isolated demo-only fixtures.
- AutoCore has **not** undergone an external third-party penetration test and must not be described as production-certified.

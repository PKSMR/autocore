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
   - Outbound LLM URLs are checked by `is_safe_local_or_https_url()` against private/link-local SSRF targets, non-decimal IPv4 notations (`0x...`, octal, integer), `[::ffff:127.0.0.1]`, and local DNS resolutions.
   - `OriginAndRateLimitMiddleware` blocks unauthorized cross-origin browser requests (`ORIGIN_FORBIDDEN`), blocks DNS rebinding via strict `Host` header allowlisting (including IPv6 `[::1]` and configured allowed origin hosts; `403 HOST_FORBIDDEN`), blocks browser cross-site fetch metadata (`Sec-Fetch-Site: cross-site` -> `403 CSRF_FORBIDDEN`), exempts read-only `/api/v1/health` and `/api/v1/ready` probes from user rate buckets, supports opt-in `AUTOCORE_TRUSTED_PROXY_HEADERS=true` behind Cloudflare Tunnel/proxies, and enforces bounded-memory per-client sliding-window rate limits (`429 RATE_LIMITED`).
   - `/api/v1/speech/transcribe` validates `Content-Length` early, caps chunked `multipart/form-data` streams before `request.form()` parsing, strictly bounds uploads to `max_audio_bytes` (`10 MB`), and rejects UTF-16 BOM (`FF FE` / `FE FF`) magic-byte spoofing.
   - Conflicting or uncertain user instructions (conflicting times/dates, hedging, or contradictory exclusions) create `ClarificationRecord` items (`intent_confirmation` / `start_at_utc`) that block approval & execution until resolved.
   - `record_plan_approvals`, `patch_action_params`, and `remove_pending_action` refuse to mutate/approve `unknown_outcome` actions; upstream rejections/cancellations invalidate approvals on dependent actions; startup `reconcile_interrupted_executions` transitions crashed `executing` rows to `unknown_outcome`.
   - `scripts/setup_models.py` and `backend/Dockerfile.llm` verify immutable SHA-256 digests cleanly, discarding corrupt/interrupted `.part` files.
   - `SecurityHeadersMiddleware` sets `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Permissions-Policy`.
   - Raw stack traces are never returned to API clients.
- **Dependency Vulnerability Hygiene:**
  - Frontend production dependencies (`npm audit --omit=dev`): `0` vulnerabilities. Frontend dev toolchain upgraded cleanly from `vitest@3.2.7` to `vitest@4.1.12` to remediate `GHSA-82fw-gwwq-j7x9`, `GHSA-qxg6-89mg-rqv8`, `GHSA-5gmw-xhrv-c9v3`, and `GHSA-85c8-ppgw-ccpr` (`npm audit`: `0` vulnerabilities total).
  - Backend Python dependencies verified via isolated `pip-audit` (`0` known vulnerabilities reported across runtime requirements and virtual environment).
5. **Privacy & Secrets:**
   - Zero secrets in code, `.env.example`, Docker images, or Git.
   - Raw microphone audio uploads are validated via magic bytes (`<= 10 MB`, `<= 60s`), written to a temporary file only if Whisper is active, and deleted immediately in `finally`.
   - `DELETE /api/v1/history` removes local plan/session records with an explicit notice that external actions are not reversed.

## Deployment Assumptions & Known Limitations
- **Default local single-user installation:** Binds to `127.0.0.1:8000` with no user login screen.
- **Before any public internet deployment:** Add user authentication, per-user tenant isolation on every database query, stricter reverse-proxy TLS/rate limiting, and isolated demo-only fixtures.
- AutoCore has **not** undergone an external third-party penetration test and must not be described as production-certified.

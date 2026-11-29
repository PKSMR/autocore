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
   - `OriginAndRateLimitMiddleware` blocks unauthorized cross-origin browser requests (`ORIGIN_FORBIDDEN`), blocks DNS rebinding via strict `Host` header allowlisting (including IPv6 `[::1]` and configured allowed origin hosts; `403 HOST_FORBIDDEN`, rejecting empty `Host` and `testserver`/`backend` when `AUTOCORE_ENV=production`), blocks browser cross-site fetch metadata (`Sec-Fetch-Site: cross-site` -> `403 CSRF_FORBIDDEN`), exempts read-only `/api/v1/health` and `/api/v1/ready` probes from user rate buckets, enforces an exact unauthenticated protected-mode GET PWA allowlist (`/`, `/index.html`, `/favicon.ico`, `/manifest.webmanifest`, `/sw.js`, `/icons/icon-192.png`, `/icons/icon-512.png`, `/icons/icon.svg`, and traversal-safe `/assets/*`) while keeping `/api/*` `401`, honors `AUTOCORE_TRUSTED_PROXY_HEADERS=true` only from loopback/private/`trusted_proxy_ips` peers, and enforces bounded-memory per-client sliding-window rate limits (`429 RATE_LIMITED`).
   - Protected Demo Auth (`AUTOCORE_DEMO_ACCESS_TOKEN`, `AUTOCORE_PROTECTED_DEMO_MODE=true`): `validate_runtime_security` fails closed if `protected_demo_mode=true` lacks a token or if `env == "production"` / `protected_demo_mode` enables diagnostics. `POST /api/v1/auth/session` validates tokens via `hmac.compare_digest` under a dedicated per-IP brute-force rate limit (`10/min`) and issues a SQLite-persisted (`demo_sessions` with `token_fingerprint`) `HttpOnly; SameSite=Lax; Path=/` (`Secure` on HTTPS) HMAC cookie (`autocore_demo_session`, `sid.exp.sig`) surviving restarts and invalidating durably on `POST /api/v1/auth/logout` or token rotation.
   - 2-Step Confirmation Proposals (`services/confirmations.py`, `router_service.py`): `POST /api/v1/assistant/route` is strictly non-mutating for `voice_auth` and `undo` (ignoring client-supplied `explicit_confirmation_context=true`), enforcing fail-closed EN/HI/Hinglish exact-match affirmative grammar (rejecting negation, questions, conditionals, reported speech, mixed instructions, and bare affirmations) and issuing a server-controlled `ConfirmationProposalRecord` (`confirmation_proposals`) bound to `session_scope`, `(plan_id, plan_version, target_action_ids, action_params_hashes)`, monotonic target `revision` (`__mapper_args__ = {"version_id_col": revision}`), canonical SHA-256 live state & linked-dependency `state_fingerprint`, locked `cancel_linked_reminders`, and TTL (`300s` default) with atomic single-use SQLite compare-and-swap consumption via `POST /api/v1/confirmations/{id}/confirm`. Plan edits, domain record mutations (`PATCH /tasks/{id}`, reminder acknowledgement, orchestration edits, replacement imports), and executions immediately invalidate pending proposals; ambiguous named undo queries require explicit candidate selection via `POST /api/v1/undo/propose`, and generic `"undo my last action"` explicitly documents chronological selection.
   - Data Portability Streaming & Bounds (`router.py`, `portability.py`): `/import/preview` and `/import/apply` enforce streaming chunked `<= 2 MiB` byte limits BEFORE parsing (`HTTP 413`), strict boolean `replace_existing` (`422` on strings like `"false"`), JSON nesting depth (`<= 12`), entity cap (`<= 5000`), strict IANA timezones, foreign-key existence checks, and stateful single-use `ImportPreviewRecord` (`import_previews`) binding `(session_scope, preview_hash, replace_existing, db_state_fingerprint, expires_at_utc)` with atomic conditional SQLite CAS consumption (rejecting modified bundles `422`, option changes `409 IMPORT_OPTIONS_CHANGED`, duplicate/raced applies `409 IMPORT_PREVIEW_ALREADY_USED`, expired previews `409 IMPORT_PREVIEW_EXPIRED`, and concurrent DB mutations `409 IMPORT_PREVIEW_STALE`). Service worker cache eviction (`frontend/public/sw.js`) is strictly scoped to `autocore-shell-*` keys.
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
  - Backend (`pip-audit --progress-spinner off` in isolated audit venv against frozen `.venv` packages, plus `pip check`): `0` known vulnerabilities.
5. **Privacy & Secrets:**
   - Zero secrets in code, `.env.example`, Docker images, or Git.
   - Raw microphone audio uploads are validated via magic bytes (`<= 10 MB`, `<= 60s`), written to a temporary file only if Whisper is active, and deleted immediately in `finally`.
   - `DELETE /api/v1/history` removes local plan/session records with an explicit notice that external actions are not reversed.

## Deployment Assumptions & Known Limitations
- **Default local single-user installation:** Binds to `127.0.0.1:8000` with no user login screen.
- **Before any public internet deployment:** Add user authentication, per-user tenant isolation on every database query, stricter reverse-proxy TLS/rate limiting, and isolated demo-only fixtures.
- AutoCore has **not** undergone an external third-party penetration test and must not be described as production-certified.

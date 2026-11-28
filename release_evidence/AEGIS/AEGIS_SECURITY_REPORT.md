# Operation Aegis — Application Security Report

## 1. Durable Demo Session Security (`backend/app/core/security.py`, `backend/app/persistence/models.py`)

- **SQLite Session Persistence (`demo_sessions`):** `DemoSessionRecord` persists `sid`, `token_fingerprint` (SHA-256 HMAC of current `AUTOCORE_DEMO_ACCESS_TOKEN`), `created_at_utc`, `expires_at_utc`, and `revoked_at_utc`.
- **Restart & Revocation Invariants:**
  - Verified both in unit tests (`test_aegis_data_and_session.py`, `aegis-reviewer` Vector 6) AND live Docker container restarts (`docker compose -f docker-compose.yml -f docker-compose.protected.yml restart backend`): an unlocked `HttpOnly; SameSite=Lax` HMAC cookie remains valid across backend restarts, immediately returns `401` after `POST /api/v1/auth/logout`, and **remains `401`** across subsequent restarts.
  - Rotating `AUTOCORE_DEMO_ACCESS_TOKEN` changes `token_fingerprint` and immediately invalidates all prior cookies (`401`).
- **Brute-Force & Transport Hardening:** `POST /api/v1/auth/session` uses `hmac.compare_digest` under a dedicated per-IP `10/min` limit. `Secure` cookie attribute is emitted when `is_https_request()` detects `https` OR `X-Forwarded-Proto: https` **only** when `AUTOCORE_TRUSTED_PROXY_HEADERS=true` from a loopback/private/`trusted_proxy_ips` peer (verified directly in live Docker containers: `Secure` emitted when `true`, omitted when `false`).

---

## 2. Runtime Fail-Closed Configuration (`backend/app/core/config.py`, `backend/app/core/security.py`, `backend/app/main.py`)

- `validate_runtime_security(settings)` runs at startup inside `create_app()`:
  - Fails closed if `AUTOCORE_PROTECTED_DEMO_MODE=true` without a non-empty `AUTOCORE_DEMO_ACCESS_TOKEN`.
  - Refuses `AUTOCORE_EXPOSE_DIAGNOSTICS=true` when `env == "production"` or `protected_demo_mode=true` (keeping `/docs`, `/redoc`, `/openapi.json`, and `/harness*` disabled at `404`).

---

## 3. Protected PWA Asset Allowlist & Service Worker Cache Privacy (`security.py`, `frontend/public/sw.js`)

- **Unauthenticated Protected-Mode GET Allowlist:** In protected demo mode, `OriginAndRateLimitMiddleware` permits unauthenticated `GET`/`HEAD` requests **only** for exact shell paths (`"/"`, `"/index.html"`, `"/favicon.ico"`, `"/manifest.webmanifest"`, `"/sw.js"`, `"/icons/icon-192.png"`, `"/icons/icon-512.png"`, `"/icons/icon.svg"`) and normalized traversal-safe `/assets/*` static bundle files.
- **Traversal & API Defense Verified:** `/api/v1/*`, `/assets/../api/v1/contacts`, `/assets/%2e%2e/api/v1/contacts`, `/assets/%2e%2e%2fapi%2fv1%2fcontacts`, `/assets/cal.ics`, and `/assets/` all return `401`.
- **Service Worker (`frontend/public/sw.js`):**
  - Cache prefix strictly scoped to `CACHE_PREFIX = "autocore-shell-"` (`CACHE_NAME = "autocore-shell-v2"`) during activate cleanup, never deleting unrelated origin caches.
  - Explicitly bypasses non-GET, cross-origin, `/api/`, `.ics`, `.csv`, `/export/`, `/import/`, and redirected/opaque/non-basic responses (`!response.redirected && response.ok && response.type === "basic"`).
  - Verified zero `/api/` entries in browser Cache Storage across open & protected E2E runs (`omegaStageBAcceptance.spec.ts`).

---

## 4. Static Analysis & Dependency Audit Summary

| Check | Result | Details |
|---|---|---|
| `ruff check --select E9,F63,F7,F82 backend/app backend/tests scripts` | **PASS (0 errors)** | Zero CI-critical syntax/undefined-name issues across all Python files. |
| `ruff check --select E,F,W --ignore E501` (App + Aegis suites) | **PASS (0 errors)** | Zero lint defects in `backend/app/` or Operation Aegis test/eval files. |
| `pip check` | **PASS** | `No broken requirements found.` |
| `npm audit --omit=dev` (`frontend/`) | **PASS (`0 vulnerabilities`)** | Zero runtime/production dependency advisories. |
| `pip-audit` (local `.venv`) | **Not installed locally** | Covered cleanly in GitHub Actions (`.github/workflows/ci.yml:26`). |

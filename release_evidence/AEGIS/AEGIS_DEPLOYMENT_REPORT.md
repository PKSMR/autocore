# Operation Aegis — Deployment, Container & Reverse-Proxy Verification Report

Verified on Windows Docker Engine **`29.9.3`** using `docker-compose.yml` and `docker-compose.protected.yml`.

---

## 1. Image Build & Configuration Validation

- **`docker compose config -q`** (ordinary open mode, zero secret keys): exit `0`.
- **`docker compose -f docker-compose.yml -f docker-compose.protected.yml config`** without `AUTOCORE_DEMO_ACCESS_TOKEN`: **failed closed** as designed (non-zero exit requiring token).
- **`docker compose -f docker-compose.yml -f docker-compose.protected.yml build`**: multi-stage build (`node:22-alpine` frontend dist -> `python:3.13-slim` non-root `autocore`) succeeded cleanly.

---

## 2. Protected Deployment Runtime Verification (`docker-compose.protected.yml`)

| Check | Command / HTTP Probe | Observed Result |
|---|---|---|
| Network Isolation | `docker network inspect autocore_autocore_internal --format "{{.Internal}}"` | **`true`** (`llm` isolated on internal network) |
| Diagnostics Disabled | `GET /docs`, `/redoc`, `/openapi.json`, `/harness` | **`404`** across all diagnostic paths |
| Unauthenticated PWA vs API | `GET /manifest.webmanifest`, `/sw.js`, `/icons/icon-192.png` vs `/api/v1/{contacts,tasks,plans}` | PWA assets **`200`** (`application/manifest+json`); private APIs **`401`** |
| Invalid Token Unlock | `POST /api/v1/auth/session` with wrong token | **`401`** |
| Trusted Reverse-Proxy HTTPS Cookie (`AUTOCORE_TRUSTED_PROXY_HEADERS=true`) | `POST /api/v1/auth/session` + `X-Forwarded-Proto: https` | **`200`**, `Set-Cookie` includes **`HttpOnly; Max-Age=28800; Path=/; SameSite=lax; Secure`** |
| Untrusted Proxy Spoof Defense (`AUTOCORE_TRUSTED_PROXY_HEADERS=false`) | `POST /api/v1/auth/session` + `X-Forwarded-Proto: https` | **`200`**, `Secure` attribute **omitted** (spoofed header ignored) |
| Persistence & Session Survival Across Container Restart | `POST /api/v1/contacts/seed-demo` -> `docker compose ... restart backend` -> `GET /api/v1/auth/session`, `/contacts` | **`authenticated: true` (`200`)** and seeded contacts intact after restart |
| Durable Logout Revocation Across Restart | `POST /api/v1/auth/logout` -> `GET /contacts` -> `restart backend` -> `GET /contacts` | **`200`** logout -> **`401`** immediately -> **`401`** after second restart |
| Stack Cleanup | `docker compose -f docker-compose.yml -f docker-compose.protected.yml down -v` | Clean teardown with volume removal |

---

## 3. Ordinary Local-First Deployment (`docker compose up -d`, Zero Secrets)

- Started cleanly with zero secret API keys.
- `GET /api/v1/ready` -> `200`, `GET /api/v1/health` -> `200` (`status="ok"`), `GET /api/v1/auth/session` -> `200` (`auth_required=false`), `GET /docs` -> `404` (`AUTOCORE_EXPOSE_DIAGNOSTICS=false` default in `docker-compose.yml`).
- Clean teardown verified (`docker compose down -v`).

---

## 4. Infrastructure Tooling & Unverified Environments

- **Local Model Weights (`scripts/setup_models.py --verify-only`):** All `6/6` SHA-256 checks `[OK]` (`faster-whisper-small` + `LFM3-1.7B-Q4_K_M.gguf` + `LFM3_LICENSE.txt`).
- **SQLite WAL Backup & Restore (`scripts/backup_db.py`):** Seeded Alembic `0003` database in `WAL` mode, executed `--backup`, `--verify`, and `--restore --force` -> `alembic_versions=["0003_aegis_confirmations_and_sessions"]`, `foreign_key_check="ok"`, `integrity_check="ok"`.
- **Untested Deployment Targets (Honest Disclosure):** Native ARM64 hardware execution (`TARGETARCH=arm64`) and live external `cloudflared` tunnel ingress were not executed in this Windows x64 session and must be verified before external deployment.

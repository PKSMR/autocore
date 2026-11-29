# Operation Omega — Deployment & Reproducibility Report

**HEAD:** `b4297ff`  
**Deployment Scope:** Keyless, Zero-Cost Local-First (`₹0` Paid APIs)

## 1. Verified Docker Compose Checks (Windows x64 Host)
- `docker compose config`: **exit 0**
- `docker compose --profile local-llm config`: **exit 0** (`autocore-llm:b12810` image `04a846a35e04` / `216MB` present on host)
- `docker compose build`: **exit 0** (multi-stage Node 22 `frontend/dist` build + Python 3.13 backend)
- `docker compose up -d`:
  - `GET /api/v1/ready` -> `200 {"status":"ready","database":"ok"}`
  - `GET /api/v1/health` -> `200 {"status":"ok","app":"AutoCore","version":"0.1.0"}`
  - `GET /` -> `200` (`820` bytes, production React SPA)
  - `GET /manifest.webmanifest` -> `200` (`AutoCore`, `standalone`)
- **Restart Persistence (`docker compose restart backend`):** Created contact (`cnt_2dae9938eafb4792`) and template (`tpl_9af1e7f9cb4f4644`) verified intact after container restart.
- **Clean Teardown:** `docker compose down -v` cleanly removed container, volume, and network (`0` containers left running).

## 2. Database Migrations & Backup/Restore
- Alembic migrations (`0001_initial` -> `0002_omega_enhancements`) upgrade cleanly from empty DB and from `0001_initial` while preserving existing rows.
- `scripts/backup_db.py` (`--backup`, `--verify`, `--restore`) verified live on SQLite WAL database (`restore_status="ok"`, `PRAGMA integrity_check=ok`, `PRAGMA foreign_key_check=ok`).

## 3. Zero-Cost Deployment Paths (`docs/DEPLOYMENT.md`)
1. **Primary:** Local Docker Compose (`docker compose up --build` or `--profile local-llm`) or local Python `uvicorn`.
2. **Protected Remote Demo:** Cloudflare Tunnel (`cloudflared`) with `AUTOCORE_ENV=production`, `AUTOCORE_EXPOSE_DIAGNOSTICS=false`, `AUTOCORE_DEMO_ACCESS_TOKEN`, `AUTOCORE_TRUSTED_PROXY_HEADERS=true`, and isolated demo DB.
3. **Conditional Cloud VM (ARM64):** OCI Always Free Ampere A1 (`backend/Dockerfile.llm` supports `TARGETARCH=arm64` with pinned SHA-256 checksum). **Honest note:** ARM64 runtime execution was **not** performed in this Windows x64 session and must be validated on actual ARM64 hardware before serving demos.

# AutoCore Deployment & Protected Demo Guide (Zero-Cost Paths Only)

AutoCore is designed as a **local-first, keyless** voice-and-text digital accessibility platform. By default, **do not expose AutoCore directly to the public internet**, because AutoCore runs single-user local workspace persistence without multi-tenant authentication.

---

## Option 1 — Primary Recommended Deployment: Local Machine / Docker Compose (Zero Cost, Maximum Privacy)

Works with **zero API keys** and zero external network dependencies once models are optionally downloaded.

### A. Keyless Deterministic Fallback Mode (Fastest Startup)
```bash
docker compose up --build -d --wait
```
Open `http://127.0.0.1:8000`. FastAPI serves both `/api/v1/*` and the production React bundle (`frontend/dist/`).

### B. Full Local AI Mode (LFM3-1.7B + Faster-Whisper Small)
1. Download pinned SHA-256 verified models once:
   ```bash
   python scripts/setup_models.py
   python scripts/setup_models.py --verify-only
   ```
2. Start backend + isolated `llama-server` container:
   ```bash
   docker compose --profile local-llm up --build -d --wait
   ```
3. Verify readiness:
   - `GET http://127.0.0.1:8000/api/v1/ready` -> `{"status":"ready"}`
   - `GET http://127.0.0.1:8000/api/v1/capabilities` -> `llm.state = "ready"`, `stt.name = "Systran/faster-whisper-small"` (`initializing` until first audio upload).

---

## Option 2 — Protected Single-User Demo Deployment (`docker-compose.protected.yml` & Cloudflare Tunnel, Zero Cost)

`docker-compose.protected.yml` layers fail-closed single-user protection onto Docker Compose:
- Requires `AUTOCORE_DEMO_ACCESS_TOKEN` at compose expansion time (fails closed if unset).
- Sets `AUTOCORE_PROTECTED_DEMO_MODE=true` and forces `AUTOCORE_EXPOSE_DIAGNOSTICS=false`.
- Isolates `llm` on an `internal: true` Docker bridge (`autocore_internal`), keeping `backend` on both `autocore_edge` and `autocore_internal`.
- Uses a separate `autocore_demo_data` volume so personal `autocore_data` is never exposed.

```bash
AUTOCORE_DEMO_ACCESS_TOKEN=<strong-random-token> docker compose -f docker-compose.yml -f docker-compose.protected.yml up --build -d --wait
```

When placing a protected instance behind a reverse proxy or Cloudflare Quick/Named Tunnel (`cloudflared`) **with strict isolation and proxy protection**:

> [!WARNING]
> Never point a public tunnel at your personal SQLite database, real contacts, or unguarded `AUTOCORE_EXPOSE_DIAGNOSTICS=true`.

1. **Use an isolated demo database & seeded synthetic contacts** (e.g., dedicated `./demo_data/autocore_demo.db`), never your personal `data/autocore.db`.
2. **Harden runtime environment variables** before starting the backend:
   ```env
   AUTOCORE_ENV=production
   AUTOCORE_EXPOSE_DIAGNOSTICS=false
   AUTOCORE_DEMO_ACCESS_TOKEN=<strong-random-token>
   AUTOCORE_TRUSTED_PROXY_HEADERS=true
   AUTOCORE_ALLOWED_ORIGINS=https://<your-tunnel-host>.trycloudflare.com
   AUTOCORE_RATE_LIMIT_PER_MINUTE=30
   ```
   When `AUTOCORE_DEMO_ACCESS_TOKEN` is set, the frontend prompts for the token via an accessible modal (`DemoAuthPrompt`) and exchanges it for an `HttpOnly; SameSite=Lax` HMAC cookie session (`POST /api/v1/auth/session`). Never pass the token in URLs. When running behind a reverse proxy or Cloudflare Tunnel whose hostname is known, include that HTTPS origin in `AUTOCORE_ALLOWED_ORIGINS` and keep `Host` header validation active (`localhost`/`127.0.0.1` plus configured allowed origin hostnames).
3. **Add proxy access control** when possible:
   - For named Cloudflare Tunnels (zero-cost tier with Cloudflare Zero Trust Access OTP/email allowlist), put Cloudflare Access in front of the hostname so unauthenticated internet scanners cannot invoke STT/LLM compute.
   - Stop the tunnel (`Ctrl+C`) immediately after the demo session.
4. **Start a Quick Tunnel (`cloudflared`)**:
   ```bash
   cloudflared tunnel --url http://127.0.0.1:8000
   ```

---

## Option 3 — Conditional Self-Hosted Cloud VM: Oracle Cloud Infrastructure (OCI) Always Free ARM64

If you already hold an eligible Oracle Cloud Always Free Ampere A1 VM (up to 4 OCPUs / 24 GB RAM at zero compute cost; availability varies by region):

- `backend/Dockerfile.llm` supports `TARGETARCH` (`amd64` -> `llama-b12810-bin-ubuntu-x64.tar.gz`, `arm64` -> `llama-b12810-bin-ubuntu-arm64.tar.gz`) with pinned SHA-256 checksum verification from `ggml-org/llama.cpp`.
- Place the instance behind Caddy/Nginx TLS + Basic Auth or Cloudflare Access before binding any external domain.
- **Note on ARM64 verification:** Windows x64 developer builds verify the `amd64` image locally; **native ARM64 runtime execution was not tested in this Windows x64 session** and must be validated directly on an ARM64 VM before serving demos.

---

## Database Backup, Verification & Restore (SQLite WAL)

Use `scripts/backup_db.py` (uses `sqlite3.Connection.backup()` so WAL frames are safely captured):
```bash
python scripts/backup_db.py --backup ./backups/autocore_backup.db
python scripts/backup_db.py --verify ./backups/autocore_backup.db
python scripts/backup_db.py --restore ./backups/autocore_backup.db --target ./data/autocore.db
```

---

## Note on Hugging Face Spaces

Free-tier Hugging Face Spaces hardware does not support arbitrary paid/persistent Docker GPU/CPU instances as a drop-in private single-user host under current platform plans without paid compute upgrades, and public Spaces expose shared unauthenticated endpoints. AutoCore therefore uses **Local Docker** (primary) and **Protected Cloudflare Tunnel / Self-Hosted Always-Free VM** as its zero-cost deployment paths.

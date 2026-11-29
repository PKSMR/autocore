# AutoCore — Voice-First, Local-First AI Orchestration Platform

**Hackathon:** Scaler × Wispr Flow — India Runs On Voice  
**Theme:** Everyday Access for All  
**Mode:** Keyless, Local-First Working Prototype (₹0 Paid API Budget)

## What AutoCore Does
Humans should not need to understand how every application works. AutoCore converts natural spoken or dictated instructions (English, Hindi, and Hinglish) into structured, dependency-aware, user-approved actions—and reports truthful execution outcomes.

Instead of acting as a chatbot or single-command assistant, AutoCore:
1. Extracts multiple interconnected actions from one natural instruction.
2. Models data and execution dependencies (e.g., changing an appointment from 10 AM to 11 AM updates the linked reminder and draft message and invalidates stale approvals).
3. Asks focused clarification questions when contacts, dates, or AM/PM times are ambiguous.
4. Requires deterministic policy checks and explicit user approval before executing any action.
5. Distinguishes **completed local actions** (calendar events, tasks, reminders) from **prepared actions awaiting user interaction** (WhatsApp chat links, email drafts, `.ics` exports).

## Feature Scope & Verification Status

### 1. Original Mandatory Features (P0)
- **Voice & Text Input:** Local Faster-Whisper CPU STT integration (when installed), Wispr Flow dictation-compatible accessible input field, and manual text fallback.
- **Multilingual Understanding:** Local LLM adapter (`llama-server` / Liquid AI `LFM3-1.7B-Q4_K_M` GGUF) + always-available deterministic English/Hindi/Hinglish fallback engine.
- **Dependency-Aware Planning & Contextual Corrections:** Time/date shifts, reminder offsets, recipient replacement, `add_action`, `revert_last`, and optimistic plan versioning (`STALE_PLAN_VERSION` protection).
- **Local Connectors:**
  - Persistent SQLite Calendar + RFC 5545 `.ics` export (UTC-normalized)
  - Persistent Local Tasks & Reminders linked to events/tasks
  - User-managed Contact Directory (with E.164 validation & disambiguation)
  - WhatsApp message preparation (`https://wa.me/...` link; user presses Send)
  - Email draft preparation (local draft + `mailto:` composer with header-injection guard)
- **Accessible Product Frontend & Fallback Harness:** Production React/TypeScript SPA (`frontend/dist`) served directly from FastAPI at `http://127.0.0.1:8000/` when built (and in Docker Compose), falling back to `backend/app/harness/index.html` only if `frontend/dist` is absent and `AUTOCORE_EXPOSE_DIAGNOSTICS=true`.

### 2. Newly Implemented Stage B Enhancements
- **Bilingual EN & HI (Devanagari) UI:** Full UI localization (`<html lang="en|hi">`), dynamic `document.title`, and `EN / हिं` header toggle.
- **Spoken Clarification, Plan Review & Voice-Guided Approvals:** Spoken clarification options, TTS echo cancellation before recording, and `voice_auth` routing with strict separation between approve and execute.
- **7-Step Guided Mode (`assistedMode`):** Streamlined step-by-step workflow with `>= 44px` touch targets, Back/Cancel, and Repeat Spoken Guidance.
- **Voice Navigation, Read-Only Retrieval & Daily Briefing:** Safe 7-route navigation (`navigate`), read-only personal-data queries (`retrieve`, including `recent` scope), and `GET /api/v1/briefing/daily`.
- **Calendar Conflict Detection & Personal Context:** Strict overlap warnings (`POST /api/v1/calendar/check-conflicts`), user preferences (`default_event_duration_minutes`, nullable `default_reminder_offset_minutes`, `briefing_on_startup`, `POST /api/v1/preferences/reset`), and interactive `OnboardingGuide`.
- **Contact Aliases, Pronunciation Hints, Templates & Record Editing:** Duplicate alias detection, `pronunciation_hint`, command templates + bounded recurrence metadata (creating a fresh reviewable plan, never auto-executing), and conversational record editing (`task_reopen`, `task_rename`, `calendar_reschedule`, `reminder_reschedule`, `reminder_cancel`).
- **Bounded Compensating Undo, Installable PWA, Data Portability & Truthful Explainability:** Confirmed undo (`GET /api/v1/undo/eligible`, `POST /api/v1/undo`), installable PWA (`manifest.webmanifest`, `sw.js` bypassing `/api/*`, `.ics`, and mutations with `autocore-shell-*` scoped cache eviction), JSON/CSV export with formula-injection sanitization + streaming size-capped (`<= 2 MiB`, `HTTP 413`) import preview/apply with strict `replace_existing` booleans and `expected_preview_hash` binding, structured EN/HI explainability, and durable SQLite-backed single-user protected demo cookie auth (`AUTOCORE_DEMO_ACCESS_TOKEN`, `docker-compose.protected.yml`).
- **Operation Aegis & Finality Transaction Authorization, State Integrity & Evaluation:** `POST /api/v1/assistant/route` is strictly non-mutating for `voice_auth` and `undo` (ignoring client confirmation flags). Confirmation proposals (`confirmation_proposals`) bind to `(session_scope, plan_id, plan_version, action_ids, action_params_hashes)`, monotonic target `revision` columns, canonical SHA-256 state & linked-dependency fingerprints, locked options, and TTL with atomic SQLite compare-and-swap single-use consumption (`POST /api/v1/confirmations/{proposal_id}/{confirm,cancel,renew}`), backed by Alembic `0004_finality_revisions_and_bindings`, explicit ambiguous-undo candidate disambiguation via `POST /api/v1/undo/propose`, stateful single-use `ImportPreviewRecord` (`import_previews`) locking `replace_existing` + live DB state fingerprints, pre-limit SQL retrieval filtering, `207` backend pytest tests (`79%` branch coverage, including PyAV audio protection tests), and `111` frontend Vitest assertions across `17` test files.

### 3. Features Requiring Manual / Physical Verification (Pending Human Execution)
- Genuine 30-recording human audio evaluation (`tests/fixtures/human_speech_manifest.json`).
- Aryan's 50-case blind unseen QA evaluation (`tests/fixtures/unseen_eval_template.json`).
- Physical Wispr Flow desktop dictation and physical browser microphone capture.
- Physical NVDA (Windows) and VoiceOver (macOS) screen-reader walkthroughs (`docs/HUMAN_QA_CHECKLIST.md`).
- Physical mobile/desktop PWA install and native ARM64 VM runtime validation.

### 4. Explicitly Deferred / Out-of-Scope Features
- Live Google Calendar OAuth sync, live Gmail/SMTP sending, automated WhatsApp sending, multi-user SaaS accounts/billing, always-listening background wake-word mic, and shell/browser/financial execution.

## Quick Start (Local Python)
No secret API keys are required.
```bash
cd frontend && npm ci && npm run build
cd ../backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
Open `http://127.0.0.1:8000/` in your browser (or `/docs` for OpenAPI). For frontend development hot-reload (`http://127.0.0.1:5173/`), also run `cd frontend && npm run dev -- --host 127.0.0.1 --port 5173`.

## Docker Startup (Keyless)
```bash
docker compose up --build
```
Optional local LLM profile (after downloading weights with `scripts/setup_models.py`):
```bash
docker compose --profile local-llm up --build
```
For zero-cost protected hackathon/judge demo paths (Local Docker, guarded Cloudflare Tunnel, and conditional OCI Always Free ARM64), see `docs/DEPLOYMENT.md`. For local development testing tools, install `backend/requirements-dev.txt`.

## Local Model Setup
Models are **not** committed to Git. To download `Systran/faster-whisper-small` and `LiquidAI/LFM3-1.7B-GGUF` (`LFM3-1.7B-Q4_K_M.gguf` + `LFM3_LICENSE.txt`) into `./models/`:
```bash
python scripts/setup_models.py
```
If models are absent or offline, AutoCore still boots immediately and operates via its deterministic fallback engine and Wispr Flow / manual text input.

## Hardware Expectations
- Consumer x86_64/ARM64 CPU laptop (no GPU required; tested on 12th Gen Intel Core i5-12500H, 16 GB RAM, CPU-only).
- Backend + SQLite + deterministic fallback require < 150 MB RAM.
- Optional `LFM3-1.7B-Q4_K_M` (~1.02 GiB GGUF, ~2.0–2.3 GB RSS) + `faster-whisper-small` (`INT8`, ~464 MB disk, ~325 MB delta RSS) run locally on CPU without paid APIs.

## Known Limitations
- WhatsApp links open a prefilled chat; AutoCore never bypasses WhatsApp or auto-sends messages.
- Email drafts are saved locally and opened via `mailto:` (or copyable text if long); no SMTP/paid email API is used.
- Local reminders are active while AutoCore is running; guaranteed background OS push notifications when the browser/app is closed are not promised.
- Live Google Calendar / Gmail OAuth connectors are P1 stubs and disabled in default keyless standalone mode.
- Local Whisper / `LFM3-1.7B` model weights require network access to Hugging Face to download initially unless pre-cached in `./models/`.

## Troubleshooting
- **Port 8000 busy:** Run `uvicorn app.main:app --port 8001` or adjust `docker-compose.yml`.
- **Microphone denied / Whisper unavailable:** Use Wispr Flow dictation or type directly into the command box.
- **Database migrations:** Handled automatically via Alembic on startup (`AUTOCORE_DATABASE_URL`).

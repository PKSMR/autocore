# AutoCore Architecture

## Architectural Style
AutoCore is implemented as a **modular monolith** in Python/FastAPI with SQLite (WAL mode + foreign keys) and an optional isolated `llama-server` container for local LLM inference. All subsystems communicate in-process through strictly typed Pydantic contracts; no subsystem can bypass the central policy and orchestration engine.

## Subsystem Layers
1. **Human Interaction (`frontend/`, `backend/app/harness/`):**
   - Production React 19 + TypeScript accessible SPA (`frontend/dist`, built into `backend/Dockerfile` and served by FastAPI at `/`; falls back to `backend/app/harness/index.html` + `/harness/harness.js` only when `frontend/dist` is absent and `AUTOCORE_EXPOSE_DIAGNOSTICS=true`).
   - Bilingual EN/HI (Devanagari) UI (`frontend/src/i18n/`), 7-step Guided Mode (`assistedMode`), installable PWA shell (`manifest.webmanifest`, `sw.js` bypassing `/api/*`, `.ics`, and mutations), explicit user-initiated mic capture, Wispr Flow-compatible input field, spoken clarification/plan review with TTS echo cancellation, approval controls, and `DemoAuthPrompt` cookie session unlock.
2. **Speech Processing (`backend/app/speech/engine.py`):**
   - Validates audio size (`<= 10 MB`), container magic bytes (`wav`, `webm`, `ogg`, `mp3`, `m4a`), and enforces `max_audio_seconds` (`<= 60s`) incrementally frame-by-frame during PyAV decode.
   - Runs `faster-whisper` (`Systran/faster-whisper-small` default, CPU `int8`, `vad_filter=True`) inside a bounded `ThreadPoolExecutor` + admission semaphore (`503 STT_BUSY` / `STT_TIMEOUT`) so `/health` and async routes never block.
   - Deletes temporary audio files immediately in `finally` blocks and sweeps orphaned `autocore_stt_*` temp files on startup.
3. **Intelligence & Routing (`backend/app/intelligence/`):**
   - `router_service.py`: Deterministic pre-LLM intent router (`navigate`, `voice_auth`, `retrieve`, `briefing`, `undo`, `record_edit`, `plan_or_correction`) with quoted-text immunity, fail-closed EN/HI/Hinglish affirmative confirmation grammar, strict `(active_plan_id, active_plan_version)` binding for `voice_auth`, and non-mutating proposal generation.
   - `llm_adapter.py`: Provider-independent `LLMProvider` protocol (`LlamaServerProvider`, `DisabledLLMProvider`) configured by default for Liquid AI `LFM3-1.7B-Q4_K_M.gguf`. Sends only bounded command text, current timestamp/timezone, contact names (no phone/email/secrets), and compact active-plan metadata. Validates JSON output strictly against `IntelligenceOutput`, and preserves complete/ambiguous deterministic analyses in hybrid arbitration without degrading multi-action or uncertain plans.
   - `fallback_parser.py`: Deterministic multilingual (English/Hindi/Hinglish) parser handling compound intents, relative dates/times, generalized negative constraints, `add_action`, `revert_last`, record edits, contextual corrections (`"2 nahi 3 baje kar dena"`), and policy rejection of unsafe requests.
4. **Planning, Confirmations, Conflicts & Explainability (`backend/app/planning/`, `backend/app/services/`):**
   - `datetime_resolver.py`: Deterministic timezone-aware resolution (`Asia/Kolkata` default) with relative date normalization (`day_after_tomorrow`, `parso`, etc.), AM/PM ambiguity detection, and offset extraction.
   - `engine.py`: Kahn topological DAG sorting with cycle rejection, clarification generation, optimistic plan versioning (`current_version`), approval invalidation, downstream data-dependency propagation, calendar conflict detection (`check_plan_calendar_conflicts`), and structured EN/HI explainability (`build_action_explanation`, `build_plan_explanation`).
   - Services: `services/confirmations.py` (server-issued `ConfirmationProposalRecord` bound to `session_scope`, `(plan_id, plan_version, target_action_ids, action_params_hashes)`, target revision, TTL, and atomic SQLite compare-and-swap consumption), `services/retrieval.py` (pre-limit SQL status/channel filtering + truthful `total_count`/`returned_count`/`has_more`), `services/briefing.py`, `services/templates.py`, `services/undo.py` (strict target validation + intervening-edit rejection), and `services/portability.py` (strict bool/depth/entity/TZ/FK/`expected_preview_hash` bounds).
5. **Policy & Safety (`backend/app/policy/engine.py`):**
   - Evaluates allowlists, schema completeness, unresolved clarifications, prerequisite failures, and canonical `(plan_id, plan_version, params_hash)` approval records.
6. **Execution & Verification (`backend/app/orchestration/engine.py`):**
   - Implements 2-phase crash-safe execution: commits `execution_claimed=True` (`status="executing"`) and `ExecutionAttempt(status="executing")` before invoking `connector.execute()` inside a `db.begin_nested()` savepoint, then commits finalized outcomes (`completed`, `awaiting_user_action`, `failed`, `blocked`, `unknown_outcome`).
7. **Connectors (`backend/app/connectors/`):**
   - Typed `ConnectorRegistry` mapping allowlisted `ActionType`s to `LocalCalendarConnector`, `LocalCalendarExportConnector` (UTC-normalized RFC 5545 `.ics` with 75-octet folding), `LocalTaskCreateConnector`, `LocalTaskCompleteConnector`, `LocalTaskReopenConnector`, `LocalTaskRenameConnector`, `LocalCalendarRescheduleConnector`, `LocalReminderConnector`, `LocalReminderRescheduleConnector`, `LocalReminderCancelConnector`, `WhatsAppPrepareConnector`, and `EmailDraftConnector`.
8. **Persistence (`backend/app/persistence/`):**
   - SQLAlchemy 2.x ORM + Alembic migrations (`0001_initial` -> `0002_omega_enhancements` -> `0003_aegis_confirmations_and_sessions`) over SQLite with `PRAGMA busy_timeout=5000`, `WAL`, `foreign_keys=ON`, `demo_sessions`, and `confirmation_proposals`, plus `scripts/backup_db.py` for WAL-safe backup/verify/restore.

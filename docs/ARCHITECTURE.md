# AutoCore Architecture

## Architectural Style
AutoCore is implemented as a **modular monolith** in Python/FastAPI with SQLite (WAL mode + foreign keys) and an optional isolated `llama-server` container for local LLM inference. All subsystems communicate in-process through strictly typed Pydantic contracts; no subsystem can bypass the central policy and orchestration engine.

## Subsystem Layers
1. **Human Interaction (`frontend/`, `backend/app/harness/index.html`):**
   - Production React 19 + TypeScript accessible SPA (`frontend/dist`, built into `backend/Dockerfile` and served by FastAPI at `/`; falls back to `backend/app/harness/index.html` only when `frontend/dist` is absent).
   - Explicit user-initiated mic capture, Wispr Flow-compatible input field, transcript editing, clarification prompts, approval controls, and Web Speech Synthesis feedback.
2. **Speech Processing (`backend/app/speech/engine.py`):**
   - Validates audio size (`<= 10 MB`), container magic bytes (`wav`, `webm`, `ogg`, `mp3`, `m4a`), and duration (`<= 60s`).
   - Runs `faster-whisper` (`Systran/faster-whisper-small` default, CPU `int8`, `vad_filter=True`) when installed and cached.
   - Deletes temporary audio files immediately in `finally` blocks.
3. **Intelligence (`backend/app/intelligence/`):**
   - `llm_adapter.py`: Provider-independent `LLMProvider` protocol (`LlamaServerProvider`, `DisabledLLMProvider`) configured by default for Liquid AI `LFM3-1.7B-Q4_K_M.gguf`. Sends only bounded command text, current timestamp/timezone, contact names (no phone/email/secrets), and compact active-plan metadata. Validates JSON output strictly against `IntelligenceOutput`.
   - `fallback_parser.py`: Deterministic multilingual (English/Hindi/Hinglish) parser handling compound intents, relative dates/times, negative constraints, contextual corrections, and policy rejection of unsafe requests.
4. **Planning & Date/Time Resolution (`backend/app/planning/`):**
   - `datetime_resolver.py`: Deterministic timezone-aware resolution (`Asia/Kolkata` default), context-aware `kal` handling, AM/PM ambiguity detection, and offset extraction.
   - `engine.py`: Kahn topological DAG sorting with cycle rejection, clarification generation, optimistic plan versioning (`current_version`), approval invalidation, and downstream data-dependency propagation.
5. **Policy & Safety (`backend/app/policy/engine.py`):**
   - Evaluates allowlists, schema completeness, unresolved clarifications, prerequisite failures, and canonical `(plan_id, plan_version, params_hash)` approval records.
6. **Execution & Verification (`backend/app/orchestration/engine.py`):**
   - Acquires an atomic DB execution claim (`execution_claimed = True WHERE execution_claimed = False AND status IN ('ready', 'approved')`).
   - Records `ExecutionAttempt` audit rows with unique `idempotency_key`s.
   - Distinguishes `completed`, `awaiting_user_action`, `failed`, `blocked`, and `unknown_outcome` (on timeout; never blindly retried).
7. **Connectors (`backend/app/connectors/`):**
   - Typed `ConnectorRegistry` mapping allowlisted `ActionType`s to `LocalCalendarConnector`, `LocalCalendarExportConnector`, `LocalTaskCreateConnector`, `LocalTaskCompleteConnector`, `LocalReminderConnector`, `WhatsAppPrepareConnector`, and `EmailDraftConnector`.
8. **Persistence (`backend/app/persistence/`):**
   - SQLAlchemy 2.x ORM + Alembic migrations (`0001_initial`) over SQLite with `WAL`, `foreign_keys=ON`, and `busy_timeout=5000`.

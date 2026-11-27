# AutoCore Engineering Progress Record

**Date:** 2026-11-27  
**Branch:** `core/pankaj`

## Environment & Connectivity Findings
- **OS & Hardware:** Windows 11 Home (64-bit), 12th Gen Intel Core i5-12500H (12 cores / 16 threads), 15.7 GB RAM, CPU-only.
- **Python Compatibility:** Verified on **Python 3.13.15** (`.venv`, Docker `python:3.13-slim` (`3.13.18` in image)) and **Python 3.14.6**.
- **Network Diagnosis:** IPv6 DNS (`AAAA`) returned unrouted IPv6 addresses on this Wi-Fi network (`curl -6` failed immediately while `curl -4` succeeded across PyPI, npm, Hugging Face, Docker Hub, and GitHub). Resolved cleanly by preferring IPv4 (`AF_INET`) in `scripts/setup_models.py` without disabling TLS verification.

## Implemented & Verified (Operation Genesis + Stabilize + Ascend + Sentinel)
- **Modular Monolith Backend (`backend/app/`):** Strict separation across speech, intelligence, planning, policy, orchestration, connectors, security, and persistence (`pytest`: `23 passed` including all Sentinel regression & security tests).
- **Operation Sentinel Semantic Safety & Uncertainty Clarifications:**
  - Added generalizable Devanagari implicit scheduling (`डॉक्टर के पास जाना है`), reported-speech message-body isolation (`_split_message_payload_clause`), post-LLM negative constraint enforcement, casual chat task-hallucination blocking (`_NON_ACTIONABLE_CHAT_PATTERNS`), and conflict/uncertainty clarifications (`intent_confirmation` & time/date conflict options).
  - Re-evaluated on `110` commands (`scripts/eval_100_commands.py`): **`108/110 (98.2%)`** overall (`40/40 = 100%` dev, `68/70 = 97.1%` held-out), **`0` unintended actions**, end-to-end fast-path `mean=0.293s`, `p50=0.0002s`, `p95=0.00s`, `max=11.49s` (raw LLM direct: `mean=8.89s`, `p50=8.44s`, `p95=14.42s`, `max=17.28s`, `peak_rss=2211.5 MB`).
- **Operation Sentinel Security, Reliability & Clean Reproducibility:**
  - Pinned immutable HF revisions + SHA-256 checksums in `scripts/setup_models.py` (default `--whisper-model small`); verified `--verify-only` against all 6 cached files AND tested clean-checkout empty-cache startup (`not_installed` / deterministic fallback) plus corrupt/partial download rejection.
  - Hardened `UNKNOWN_OUTCOME` approval/edit immunity, downstream rejection approval invalidation, executing-worker concurrency skip, and bounded `/speech/transcribe` streaming upload limits.
  - Added team QA runners & templates (`scripts/eval_human_speech.py`, `tests/fixtures/unseen_eval_template.json`, `tests/fixtures/human_speech_manifest.json`) for Aryan's unseen evaluation and Pankaj/Daksh/Aryan's genuine human audio recordings.
- **LFM3-1.7B Migration (`LiquidAI/LFM3-1.7B-GGUF`, `Q4_K_M`, LFM Open License v1.0):**
  - Removed all Qwen3 weights from the machine (`models/llm/Qwen3-1.7B-Q4_K_M.gguf*` deleted; historical Qwen3 benchmark numbers preserved in `docs/MODELS.md`).
  - Configured `LlamaServerProvider` with official LFM3 sampling (`temperature=0.1`, `top_k=50`, `repeat_penalty=1.1`, `chat_template_kwargs={"enable_thinking": False}`), grammar-constrained `response_format={"type": "json_schema"}` derived from `IntelligenceOutput.model_json_schema()`, and strict Pydantic `extra="forbid"` validation.
  - Evaluated independently on **110 diverse commands** (`scripts/eval_100_commands.py`: 40 dev + 70 unseen held-out commands):
    - Raw LFM3 schema validity: **`109/110 (99.1%)`** (`40/40` dev, `69/70` held-out; up from `1/110` prior to `json_schema` + prompt refinement).
    - Raw LFM3 standalone semantic accuracy (without fallback overrides): **`78/110 (70.9%)`** (`30/40` dev = `75.0%`, `48/70` held-out = `68.6%`).
    - Deterministic fallback usage (`interpretation_mode == "deterministic_fallback"`): `45/110 (40.9%)`.
    - **Final Hybrid Accuracy:** **`40/40 (100.0%)`** on dev, **`66/70 (94.3%)`** on held-out, **`106/110 (96.4%)`** overall (`cold=1.52s`, `warm_mean=9.23s`, `22.1 tok/s`, `peak_rss=2200.3 MB`).
- **Speech Recognition Upgrade (`Systran/faster-whisper-small`):**
  - Benchmarked `faster-whisper-base` (`141.0 MB`, `139.6 MB` delta RSS, `1.17–2.65s`) vs `faster-whisper-small` (`463.7 MB`, `325.3 MB` delta RSS, `3.13–8.15s`) with `edge-tts` Indian voices (`scripts/eval_whisper_compare.py`).
  - Promoted `Systran/faster-whisper-small` as default because `base` misheard `"10 nahi, 11 baje"` -> `"10, 9, 11 baje"` and `"mat"` -> `"mad"`, whereas `small` transcribed both accurately and improved Hindi Devanagari output.
  - Fixed `SpeechService` (`backend/app/speech/engine.py`) to load only the configured model slug (`models/whisper/<slug>/model.bin`) and withhold host filesystem paths from `/capabilities`.
- **Dockerized Local AI (`docker-compose.yml` + `backend/Dockerfile.llm`):**
  - Built non-root `autocore-llm:b12810` (`ubuntu:24.04` + official `llama.cpp` `b12810` CPU server) under `profiles: ["local-llm"]` with zero exposed host ports and `mem_limit: 3500m`.
  - Verified full Docker E2E audio-to-execution workflow (`edge-tts` Hinglish audio -> `POST /speech/transcribe` via Whisper Small -> `LFM3-1.7B` 3-action plan -> audio correction `"10 nahi, 11 baje."` -> v2 propagation -> `409 STALE_PLAN_VERSION` check -> execution -> `docker compose restart backend` SQLite persistence -> `docker compose stop llm` deterministic fallback).
- **Security & Concurrency Hardening:**
  - Added strict `Host` header validation (`403 HOST_FORBIDDEN` DNS rebinding defense), `Sec-Fetch-Site: cross-site` blocking (`403 CSRF_FORBIDDEN`), bounded rate-limiter bucket eviction (`<= 1024` entries), startup crash recovery (`reconcile_interrupted_executions` moving wedged `executing` actions to `unknown_outcome`), and downstream `data_dependencies` approval invalidation when upstream actions are cancelled.

## Remaining / Team-Owned Scope
- **Daksh (`frontend/`):** Frontend UI delivered on `frontend/daksh` (`7f5f7f0`) and merged into `main` (`f650e93`).
- **Aryan (`tests/e2e/`, pitch, demo):** Independent QA, genuine human microphone audio collection per `docs/TEST_PLAN.md`, ≤ 3-minute YouTube demo video, PDF pitch deck, and final submission verification.

## Operation Convergence (Frontend Integration & Hardening)
- **Integration & Production Serving (`backend/Dockerfile`):** Added a Node 22 multi-stage build (`frontend-builder`) to `backend/Dockerfile` so `docker compose up --build` compiles `frontend/dist` and serves the production React SPA directly through FastAPI at `http://127.0.0.1:8000/` with zero separate frontend hosting and zero API keys. Updated stale `AUTOCORE_LLM_MODEL_PATH` to `LFM3-1.7B-Q4_K_M.gguf`.
- **AM/PM Clarification & Hardcoded Time Fixes (`backend/app/services/plans.py`, `backend/app/planning/engine.py`, `backend/app/planning/datetime_resolver.py`, `backend/app/intelligence/`):**
  - Reproduced and fixed the high-severity `meridiem` bug (`frontend/BACKEND_ISSUES.md`) where `"Tomorrow 8 o'clock dentist appointment add karo"` resolved `"pm"` to `10:00 PM IST` (`2026-11-29T16:30:00Z`) instead of `8:00 PM IST`.
  - Removed hardcoded `"tomorrow 10 {mer}"` / `hour=10` / `+ timedelta(days=1)` fallbacks; `resolve_clarification` now resolves against `plan.source_transcript`, `plan.created_at`, and clarification `(hour, minute)` hints, handles midnight/noon (`12 AM`/`12 PM`), prompts for the date when omitted rather than guessing `"tomorrow"`, avoids spurious `reminder_offset_or_time` clarifications when `offset_minutes` is already set on a linked reminder, and propagates clarified times to dependent reminders and WhatsApp/email drafts.
  - Added strict `validate_action_params` enforcement inside `LlamaServerProvider.infer_structured` so malformed LLM action payloads fall back safely to deterministic parsing instead of raising HTTP `500 INTERNAL_ERROR`, plus server-side exception logging in `handle_unexpected_error`.
  - Hardened `patch_action_params` to validate/normalize edited phone/email addresses, recalculate linked reminder timestamps on offset edits, and close satisfied pending clarifications.
- **Accessibility Polish (`frontend/src/components/layout/AppShell.module.css`):** Removed the transient `background-color` CSS transition on `.navLink` that briefly produced a `3.7:1` / `2.58:1` mid-transition contrast state flagged by `@axe-core/playwright` during rapid route navigation.
- **Verified Checks:**
  - `pytest -v`: **45 passed** (`backend/tests/`, including 22 new/expanded unit & integration regression cases in `test_meridiem_and_time_regression.py` and `test_more_workflows.py`).
  - Frontend: `npm run typecheck` (0 errors), `npm test` (10 files, **77 passed**), `npm run build` (`vite build` succeeded).
  - Playwright + `@axe-core/playwright` (`PLAYWRIGHT_CHANNEL=msedge` against live Docker `autocore-backend` serving `frontend/dist` at `http://127.0.0.1:8000/`): **2 passed** (`releaseVerification.spec.ts` + `zz_meridiemClarification.spec.ts`), `0` WCAG 2.2 AA Axe violations across all 7 routes, `0` horizontal overflow down to `320px`.
  - Live Docker stack (`LFM3-1.7B-Q4_K_M.gguf` + `Systran/faster-whisper-small` + SQLite restart persistence): verified `edge-tts` English & Hindi transcription (`status="transcription_successful"`, `0` leftover `/tmp/autocore_stt*` files), `local_llm` multi-action plan interpretation/correction/approval/execution, `awaiting_user_action` draft handoffs, and data persistence across `docker compose restart backend`. Note: live microphone capture and physical screen-reader/Wispr Flow device checks remain hardware/desktop-dependent and were not performed in this headless environment.

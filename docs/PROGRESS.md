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

## Operation Apex (Security, Intelligence, Portability & Release Qualification)
- **Branch:** `release/apex` (from `main` checkpoint `78631bb7c1418a66dc763da92838b9f6655524fc`).
- **Frontend Dependency Hardening (`frontend/package.json`, `frontend/package-lock.json`, `frontend/vitest.config.ts`):**
  - Identified 3 dev-only npm advisories (`vitest@3.2.7` critical/moderate via `@vitest/mocker@3.2.7` `GHSA-82fw-gwwq-j7x9` / `GHSA-qxg6-89mg-rqv8` and `tinypool@1.1.1` `GHSA-5gmw-xhrv-c9v3` / `GHSA-85c8-ppgw-ccpr`; `0` prod vulnerabilities).
  - Upgraded `vitest` cleanly to `4.1.12` (compatible with `vite@^6.0.0`, zero framework rewrites) and removed obsolete `minWorkers` from `vitest.config.ts`.
  - Post-upgrade `npm audit` and `npm audit --omit=dev`: **`0` vulnerabilities** across all `215` packages.
- **Backend Dependency Audit (`pip-audit` in isolated temp venv):**
  - Audited both frozen `.venv` packages (`65` packages) and `backend/requirements.txt`: **`0` known vulnerabilities found**; `pip check`: no broken requirements.
- **Intelligence Regression Fixes (`backend/app/intelligence/fallback_parser.py`, `backend/app/intelligence/llm_adapter.py`, `backend/tests/test_unit_core.py`):**
  - Fixed generalizable multi-modifier plan cancellation (`_CANCEL_PLAN_RE`), standalone event noun / `.ics` scheduling inference (`_CALENDAR_CUES` + `has_ics` reinforcement excluding `standup comedy` and bare `export .ics`), clean `.ics` title extraction, and Guard 4b deduplicating past-tense and same-slot duplicate `calendar_create_event` LLM outputs (resolving `hold_07`, `hold_26`, `hold_42`, and `dev_16`).
  - Re-ran 110-command benchmark (`scripts/eval_100_commands.py`): **`guarded_hybrid=110/110 (100.0%)`** (`dev=40/40`, `held_out=70/70`, `unintended=0`, `missing=0`, `param_accuracy=110/110`) and **`fast_hybrid=110/110 (100.0%)`** (`mean=0.368s`, `p50=0.0002s`, `max=11.13s`; raw LLM `mean=8.02s`, `p50=7.88s`, `22.9 tok/s`, `peak_rss=2253.7 MB`). *Honest note:* the `held_out` set (`n=70`) in `scripts/eval_100_commands.py` has now influenced fixes and is tracked as a regression suite; Aryan's 50-case unseen QA evaluation remains separate (`tests/fixtures/unseen_eval_template.json`).
- **Playwright Cross-Browser & Docker Portability (`frontend/playwright.config.ts`, `frontend/src/components/layout/AppShell.tsx`):**
  - Updated `playwright.config.ts` to default to Playwright-managed `chromium` when `PLAYWRIGHT_CHANNEL` is unset while supporting optional `PLAYWRIGHT_CHANNEL` and `PLAYWRIGHT_BROWSER` (`chromium` / `firefox` / `webkit`). Added `onMouseDown={(e) => e.preventDefault()}` on `.skip-link` in `AppShell.tsx` so WebKit pointer clicks preserve synchronous focus on `<main id="main-content" tabIndex={-1}>`.
  - Verified against rebuilt Docker containers & fresh isolated DB volumes: Playwright Chromium default (`local-llm` & keyless fallback) **`2/2` PASS**, Microsoft Edge (`msedge`) **`2/2` PASS**, and Playwright WebKit (`webkit`) **`2/2` PASS** (`0` Axe WCAG 2.2 AA violations across all 7 routes, `0` horizontal overflow down to `320px`).
  - Confirmed Windows Playwright Firefox (`firefox-1572`, `159.0`) default crash (`browserContext.newPage: Target crashed`) is **environmental** (fails identically on `about:blank` with zero AutoCore code; launches cleanly with `MOZ_DISABLE_CONTENT_SANDBOX=1`, where `zz_meridiemClarification` passes and `AxeBuilder` hits a Windows `frame.evaluate` page crash).
- **Human Speech & Unseen QA Preparation (`tests/fixtures/human_speech_manifest.json`, `scripts/eval_human_speech.py`):**
  - Expanded manifest to **30 balanced speaker slots** (`10` each for Pankaj, Daksh, Aryan) across English, Hindi Devanagari, Hinglish, quiet/noisy/rapid conditions, critical tokens, negations, corrections, clarifications, `.ics` export, and refusals (`EXIT=2` when audio unrecorded; `4/4` starter cases pass on `--eval-json`).
- **Docker Full-Stack & Speech Verification:**
  - Verified clean `docker compose --profile local-llm up --build -d` + `docker compose up -d` (fallback), `edge-tts` Hinglish audio via live `faster-whisper-small` (`status="transcription_successful"`, `0` leftover `autocore_stt*` files in `/tmp`), `8:00 PM IST` (`14:30 UTC`) AM/PM clarification, `409 STALE_PLAN_VERSION`, `403 POLICY_REJECTED`, duplicate execution guard, restart persistence across `docker compose restart backend`, and fallback continuity after `docker compose stop llm`.
- **Remaining Human / Hardware Verification (Unperformed in Headless Environment):**
  - Physical Wispr Flow desktop dictation (`docs/TEST_PLAN.md`), physical microphone capture & 3-speaker genuine human audio recordings (`tests/fixtures/human_speech_manifest.json`), physical NVDA (Windows) and VoiceOver (macOS) screen-reader checks, and Aryan's 50-case blind unseen QA set (`tests/fixtures/unseen_eval_template.json`).

## Final Engineering Remediation & Hardening (`release/autocore-final`)
- **Temporal, Validation & Concurrency Fixes (`backend/app/planning/datetime_resolver.py`, `planning/engine.py`, `core/errors.py`, `api/v1/router.py`):**
  - Refactored `resolve_datetime` into a 10-step deterministic resolver with Devanagari digits (`०-९`), negated meridiem handling (`"8 not AM"`), noon/midnight bounds, Hindi `saade`/`sava`/`paune`, `"this"` vs `"next"` weekday separation, `"tonight"` / Hinglish weekday spellings (`Somwar`..`Raviwar`), strict calendar/minute bounds (`14:99` / `2026-02-30` -> `422`), DST nonexistent/repeated fold options, and past warnings.
  - Decoupled `POST /api/v1/commands/interpret` SQLite `BEGIN IMMEDIATE` write transactions from synchronous LFM3 HTTP inference (`concurrent_contact_ms=4.3ms` while slow LFM3 inference ran; concurrent edits increment version and return `409 STALE_PLAN_VERSION`).
  - Fixed `recompute_plan_states` (`{completed, ready}` -> `"ready"` instead of `"awaiting_approval"`) and `create_app(settings)` lifespan `app.state.custom_settings` binding (verified via child process crash `os._exit(99)` SQLite WAL restart recovery -> `unknown_outcome`, `0` double execution).
- **Intelligence Optimization & Blind Holdout Evaluation (`backend/app/intelligence/llm_adapter.py`, `fallback_parser.py`, `services/contacts.py`):**
  - Added compact wire JSON schema (`_WIRE_NEW_PLAN_SCHEMA` / `_WIRE_CORRECTION_SCHEMA`), deduplication, dangling dependency reference pruning, Devanagari-to-Latin contact transliteration, and negated clause stripping.
  - **Measured Suite Results (`eval_release_suite.py`):**
    - `eval110`: `deterministic=110/110 (100.0%)`, `guarded_hybrid=110/110 (100.0%)` (`p50=2637.7ms`), `hybrid_fast_path=110/110 (100.0%)` (`p50=0.26ms`).
    - `frozen_116`: `deterministic=114/116 (98.28%)`, `guarded_hybrid=112/116 (96.55%, valid=100.0%, dep=21/21, unsafe=100.0%)`, `hybrid_fast_path=113/116 (97.41%, valid=100.0%, dep=21/21, unsafe=100.0%, p50=0.41ms)`.
    - Unseen sealed `holdout_64` (`blind_holdout_60.json`, 64 cases): `valid=100.0%`, `unsafe_rejection=100.0%` (`0` false accepts), `intent=49/64 (76.56%)` across `deterministic`/`guarded_hybrid`/`hybrid_fast_path`.
- **Frontend, Accessibility & Security Hardening:**
  - Added `ErrorBoundary`, above-fold composer error surfacing with active plans, offline preference `PATCH` sync, speech cancel guard, Whisper vs Wispr source priority, modal background `inert` trapping, unresolved `{datetime}` placeholder display, strict phone/email edit validation, and discard confirmation on pending plans.
  - Hardened `SecurityHeadersMiddleware` (`Content-Security-Policy`), IPv6 `[::1]` Host parsing, chunked multipart streaming byte cap before `request.form()`, SSRF non-decimal IP & DNS resolution guards, and UTF-16 BOM (`FF FE`) rejection in `detect_audio_format`.
  - Split `backend/requirements.txt` (runtime only) from `backend/requirements-dev.txt`, added `.github/workflows/ci.yml`, pinned `TARGETARCH` SHA-256 verification in `backend/Dockerfile.llm`, and documented zero-cost local / protected Cloudflare Tunnel / OCI Always Free ARM64 paths in `docs/DEPLOYMENT.md`.
- **Verified Automated Suite Totals:**
  - Backend pytest + portable audit suite: **`127 passed`** (`-W error::sqlalchemy.exc.SAWarning`); fresh isolated git clone fallback pytest: **`101 passed`**.
  - Frontend: `tsc` `0` errors; Vitest `11` files **`81 passed`** (`77.79%` Stmts, `67.94%` Branch, `76.97%` Funcs, `80.24%` Lines); Vite production build succeeded.
  - Playwright E2E + Axe WCAG 2.2 AA (isolated clean production server per browser): Chromium **`2/2 PASS`**, Edge **`2/2 PASS`**, WebKit **`2/2 PASS`**. Also `chromium` **`2/2 PASS`** against live Docker `:8000` (with live Whisper Small `edge-tts` transcription `5.71s`, `0` `/tmp` leftovers).
  - Dependency & Model Audits: `pip-audit` `0` vulnerabilities, `npm audit` `0` vulnerabilities, `scripts/setup_models.py --verify-only` all `6` artifacts `[OK]`, `eval_human_speech.py --eval-json` `4/4` (`--audio-manifest`: `30` unrecorded slots ready for human voices).

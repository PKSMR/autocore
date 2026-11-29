# Operation Aegis — Issue Register & Remediation Log

**Baseline Commit:** `bd897eabe495297197add0f98e0de1f76ce7c2dc` (`release/omega`)  
**Remediation Branch:** `release/aegis`  
**Commits Integrated:** `1c214f7`, `7a62e80`, `0613118`, `15b624f`, `c23766c`, `fa81f6b`, `27aee4c`, `9e17201`

---

## Remediated Defects

| ID | Priority | Component | Verified Root Cause on Baseline (`bd897ea`) | Fix Commit(s) | Verification Evidence |
|---|---|---|---|---|---|
| `AEG-01` | **P0** | Voice Authorization Grammar | Permissive regex/substring matching accepted negations, questions, conditionals, reported speech, mixed commands, and bare `"ok"`/`"yes"` when `explicit_confirmation_context=true`. | `7a62e80` | Exact EN/HI/Hinglish full-string grammar (`router_service.py`), adversarial rejection tests in `test_aegis_authz_adversarial.py`, `aegis-reviewer` Vector 1 **PASS**. |
| `AEG-02` | **P0** | Direct Route Mutation & Client Bypass | `POST /api/v1/assistant/route` executed approvals, executions, cancellations, and undo directly from voice text when client sent `explicit_confirmation_context=true`. | `1c214f7`, `7a62e80`, `0613118` | Added `confirmation_proposals` (`0003`), `services/confirmations.py`, `/confirmations/{id}/{confirm,cancel,renew}`; `/assistant/route` non-mutating & ignores client confirmation flag; frontend 2-step `ConfirmationProposal` UI (`aegisSafety.test.tsx`). |
| `AEG-03` | **P0** | Stale/Cross-Session Replay & Binding | No server-side proposal bound `(session_scope, plan_id, plan_version, action_ids, params_hashes)` with TTL and atomic single-use consumption; plan mutations didn't invalidate prior voice intents. | `1c214f7`, `7a62e80` | Compare-and-swap SQLite consumption (`rowcount == 1`), `invalidate_proposals_for_plan` on edits/clarifications/exec, `409`/`403` tests + `aegis-reviewer` Vector 4 **PASS**. |
| `AEG-04` | **P1** | Pre-Limit Retrieval Filtering | `services/retrieval.py` sliced queries to `limit` before applying `status_filter`/`channel_filter` in Python, returning empty/partial results and inaccurate `total_count`/`has_more`. | `1c214f7` | Pushed status/channel predicates into SQL queries before `LIMIT`; added truthful `total_count`, `returned_count`, `has_more`; tested in `test_aegis_data_and_session.py`. |
| `AEG-05` | **P1** | Unsafe Undo Fallback | Undo routing/execution could match unconfirmed fallback candidates or mutate without target revision verification. | `1c214f7`, `7a62e80` | Removed unsafe fallback in `router.py`; added strict matching (`filter_undo_candidates`) and `expected_target_updated_at` check (`aegis-reviewer` Vector 5 **PASS**). |
| `AEG-06` | **P1** | Volatile In-Memory Demo Sessions | `DemoSessionManager` tracked sessions only in process memory; backend restart invalidated active sessions (and revocations could lose state across restart). | `1c214f7`, `7a62e80` | Backed sessions with `DemoSessionRecord` (`demo_sessions`) + `token_fingerprint`; verified across real Docker `restart backend` (cookie valid after restart; logout stays `401` after restart). |
| `AEG-07` | **P1** | Protected Mode Diagnostics & Runtime Validation | Protected compose profile lacked an enforced failsafe when `AUTOCORE_DEMO_ACCESS_TOKEN` was missing or `AUTOCORE_EXPOSE_DIAGNOSTICS=true`. | `1c214f7`, `0613118` | Added `protected_demo_mode`, `validate_runtime_security`, and `docker-compose.protected.yml` (`AUTOCORE_DEMO_ACCESS_TOKEN:?...`, internal `llm` network, diagnostics `false`). |
| `AEG-08` | **P1** | Protected PWA Assets & SW Cache Eviction | PWA assets needed clean unauthenticated access without weakening `/api/*`, and `sw.js` cleaned caches without a prefix filter. | `1c214f7`, `0613118` | Exact traversal-safe GET allowlist in `security.py`; `sw.js` `CACHE_PREFIX = "autocore-shell-"` + `!response.redirected`; verified in Chromium/Edge/WebKit Protected E2E & Docker. |
| `AEG-09` | **P1** | Import Body Buffering & Weak Validation | `/import/preview` & `/import/apply` read full `request.body()` before rejecting `> 2 MiB`; coerced string `replace_existing="false"` truthily; lacked depth/entity/preview-hash binding. | `1c214f7`, `7a62e80` | Streaming chunked `_read_import_body` (`413` before buffering), `parse_strict_bool` (`422`), `MAX_IMPORT_DEPTH=12`, `MAX_IMPORT_ENTITIES=5000`, `expected_preview_hash`, strict TZ/FK checks. |
| `AEG-10` | **P1** | Circular Evaluator Scoring (`got_actions = list(exp_actions)`) | `scripts/eval_human_speech.py` copied expected action lists (lines 90 & 185) and returned `100.0` on zero denominators, hiding false positives. | `c23766c` | Removed shortcuts, added real pre/post snapshots, `Counter` diffs, DB side-effect verification, completion denominators, and 7 self-tests (`test_evaluator_integrity.py`). |
| `AEG-11` | **P1** | `qa_sample_02`, `BH-040`, Hybrid Arbitration | `"2 nahi 3 baje kar dena"` failed starter unseen QA (`3/4`); `"mat karo"` single-action negation over-refused (`BH-040`); LLM could overwrite complete/ambiguous deterministic output. | `c23766c` | Repaired `qa_sample_02` + 7 time-correction variants (`4/4` on unseen starter), fixed `BH-040`, hardened hybrid arbitration (`test_aegis_intelligence.py`: 14 tests). |
| `AEG-12` | **P1** | WebKit E2E `voiceConfirmTranscript` Race | Passive `useEffect([workflow.voiceAuthState])` in `HomeView.tsx` wiped `.fill("Approve all")` asynchronously after `Cancel proposal` in WebKit. | `15b624f` | Replaced async `useEffect` clear with synchronous reset inside `onSubmitVoiceConfirm`; WebKit Open & Protected pass (`omegaStageBAcceptance.spec.ts`). |
| `AEG-13` | **P1** | Stale Benchmark Line Endings & Enhancement Runner (Found in Review) | Git CRLF checkout broke raw SHA-256 for packaged `regression_64`/`holdout_v2_48`; `eval_omega_suite.py` & `omega_enhancement_eval.json` still expected single-step route mutations on `enh_va_01/02/07`. | `fa81f6b`, `27aee4c`, `9e17201` | Pinned archive `-text` attributes in `.gitattributes`; updated enhancement runner to verify read-only proposal then `/confirmations/{id}/confirm` + fail-closed `"yes"` (`29/29 PASS`). |

---

## Remaining Open / Non-Code Prerequisites

| ID | Category | Description | Status |
|---|---|---|---|
| `AEG-H01`..`H05` | Physical / Human QA | 30 genuine multi-speaker recordings, 50-case unseen Aryan QA set, physical Wispr Flow / browser mic / NVDA / VoiceOver / PWA install, ARM64 runtime. | **Open** (`docs/HUMAN_QA_CHECKLIST.md`, honestly withheld) |
| `AEG-E01` | Environment Tooling | `pip-audit` package not installed inside local `.venv` (covered cleanly in GitHub Actions `.github/workflows/ci.yml`; local `pip check` & `npm audit --omit=dev` ran and passed). | **Documented** |
| `AEG-E02` | Upstream Browser Binary | Playwright `firefox-1572` crashes on Windows `newPage()` even on minimal static HTML (`Target crashed`). | **Documented** (upstream Windows binary issue) |

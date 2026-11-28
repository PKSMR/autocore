# Operation Aegis — Evaluation Integrity & Adversarial Self-Audit Report

## 1. Remediated Evaluation Flaws (`AEG-10`, `AEG-13`, Commit `c23766c`, `27aee4c`)

Independent audit uncovered circular evaluation logic in Operation Omega (`scripts/eval_human_speech.py` and benchmark helpers) where:
1. Missing response comparisons could fall back to `got_actions = list(exp_actions)`, manufacturing false-positive passes.
2. Zero-denominator accuracy metrics could return `else 100.0` instead of `None` (`N/A`).
3. Completion, execution-status, and persisted database side-effect checks did not verify exact `Counter` multiplicity, pre/post plan diffs, or actual persisted entity rows.
4. `scripts/eval_omega_suite.py` and `tests/fixtures/omega_enhancement_eval.json` later needed alignment after Operation Aegis converted `/assistant/route` voice confirmation to 2-step `ConfirmationProposalRecord` issuance and routed bare `"yes"` fail-closed to `voice_auth`/`rejected`.

---

## 2. Implemented Structural Safeguards

1. **Zero Circular Expected Copies:** Removed all `got_actions = list(...)` fallbacks in `scripts/eval_human_speech.py`; missing actions, extra hallucinated actions, wrong recipients, or wrong action counts fail deterministically.
2. **Honest Zero-Denominator Handling (`safe_rate_pct`):** `safe_rate_pct(0, 0)` returns `None` (`N/A`) rather than `100.0`, preventing empty slices from inflating metrics.
3. **Persisted Side-Effect & Multiplicity Diffs:**
   - `snapshot_persisted_state` & `verify_persisted_side_effects` query live API collections (`/api/v1/calendar/events`, `/api/v1/tasks`, `/api/v1/reminders`, `/api/v1/drafts`, `/api/v1/undo/eligible`) before and after execution, checking exact row count deltas and respecting `LINKED_ACTIVE_REMINDERS`.
   - `evaluate_correction_transition` verifies `current_version` increments, approval invalidation (`ready`/`approved` cleared), and `Counter` multiplicity changes.
4. **Evaluator Integrity Self-Test Suite (`backend/tests/test_evaluator_integrity.py`, 7 tests):**
   - Explicitly injects falsified evaluator inputs (wrong time `16:00` vs `15:00`, fake draft `status="sent"`, missing expected action, un-invalidated stale approval, zero-denominator metric) and proves every falsified case fails reliably.
5. **Strict Dataset Exposure & Separation (`tests/fixtures/benchmarks/`):**
   - Packaged `blind_benchmark_116_frozen.json` (`FROZEN_BENCHMARK`, SHA-256 `22dec9f3...`), `regression_64_retired.json` (`RETIRED_REGRESSION_SET`, SHA-256 `ca22b2a9...`), and `blind_holdout_v2_48.json` (`EXPOSED_REGRESSION_SET`, SHA-256 `d3e181fc...`) with `manifest.json` + `.gitattributes` `-text` archive-byte pinning so SHA-256 checks pass on both Windows and Linux CI.
   - Kept `tests/fixtures/unseen_eval_template.json` and `tests/fixtures/human_speech_manifest.json` strictly isolated for independent human QA.
6. **Enhancement Runner Alignment (`27aee4c`):** Updated `scripts/eval_omega_suite.py:1149-1178` to assert `/assistant/route` stays `is_read_only=True` with zero persisted side effects and issues a `"pending"` proposal before confirming via `POST /api/v1/confirmations/{id}/confirm`. Re-verified `29/29 (100.0%)`.

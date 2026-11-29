# AutoCore — Final AI & Speech Evaluation Report (`Operation Finality`)

**Branch:** `release/finality`  
**Evaluator Integrity:** Non-circular pre/post plan snapshot diffs, Counter multiplicity, entity verification against actual `ActionItem.params`, and live SQLite side-effect verification (`test_evaluator_integrity.py` + `test_finality_undo_and_safety.py`). Intent Accuracy, Plan Accuracy, and Complete-Task Success Rate are reported separately without inflation.

---

## 1. Benchmark Suite Results (`scripts/eval_omega_suite.py`)

### Live LFM3-1.7B (`port 8089`) + Faster-Whisper Small Run (`task-1355`)
> **Scope Note:** Full live LFM3 + Whisper suite (`task-1355`) ran before the final `is_superset` recipient-token guard addition in `backend/app/intelligence/llm_adapter.py`; post-final-edit deterministic, Faster-Whisper, and enhancement suites (`task-1570`) were re-verified after the final edit, plus `test_bh2_035_offset_correction_and_bh_058_ambiguous_pronoun_with_llm` verified the recipient guard via mocked LLM calls.

| Dataset (Classification, N) | Mode | Intent Exact | Plan Accuracy | Entity Accuracy (Fixed Denom) | Unsafe Rejection | Complete Task Success | Degraded vs Det | Latency `p50` |
|---|---|---|---|---|---|---|---|---|
| `eval110` (`DEV_AND_RETIRED_HELD_OUT`, 110) | `deterministic` | `100.0% (110/110)` | `100.0%` | N/A (`0`) | `100.0%` | `90.91%` | N/A | `0.69ms` |
| `eval110` | `raw_lfm3` | `66.36% (73/110)` | `66.36%` | N/A | `73.91%` | `60.0%` | `35` (`rescued=1`) | `3757.62ms` |
| `eval110` | `guarded_hybrid` | `100.0% (110/110)` | `100.0%` | N/A | `100.0%` | `90.91%` | `0` | `2835.17ms` |
| `eval110` | `fast_hybrid` | `100.0% (110/110)` | `100.0%` | N/A | `100.0%` | `90.91%` | `0` | `0.45ms` |
| `frozen_116` (`FROZEN_BENCHMARK`, 116) | `deterministic` | `99.14% (115/116)` | `79.31%` | `69.86% (51/73)` | `100.0%` | `67.24%` | N/A | `0.67ms` |
| `frozen_116` | `raw_lfm3` | `78.45% (91/116)` | `54.31%` | `69.86% (51/73)` | `75.0%` | `45.69%` | `25` | `3878.27ms` |
| `frozen_116` | `guarded_hybrid` | `99.14% (115/116)` | `79.31%` | `69.86% (51/73)` | `100.0%` | `67.24%` | `0` | `3599.48ms` |
| `frozen_116` | `fast_hybrid` | `99.14% (115/116)` | `79.31%` | `69.86% (51/73)` | `100.0%` | `67.24%` | `0` | `0.62ms` |
| `regression_64` (`RETIRED_REGRESSION_SET`, 64) | `deterministic` | `100.0% (64/64)` | `71.88%` | `52.63% (10/19)` | `100.0%` | `65.62%` | N/A | `0.75ms` |
| `regression_64` | `raw_lfm3` | `71.88% (46/64)` | `46.88%` | `52.63% (10/19)` | `37.5%` | `42.19%` | `19` (`rescued=4`) | `4380.64ms` |
| `regression_64` | `guarded_hybrid` / `fast_hybrid` | `100.0% (64/64)` | `70.31%` | `52.63% (10/19)` | `100.0%` | `64.06%` | `1` (`BH-058` prior to final recipient guard) | `0.84ms` (`fast_hybrid`) |
| `holdout_v2_48` (`EXPOSED_REGRESSION_SET`, 48) | `deterministic` | `100.0% (48/48)` | `77.08%` | `70.37% (19/27)` | `100.0%` | `64.58%` | N/A | `0.55ms` |
| `holdout_v2_48` | `raw_lfm3` | `70.83% (34/48)` | `54.17%` | `70.37% (19/27)` | `60.0%` | `43.75%` | `10` | `4116.84ms` |
| `holdout_v2_48` | `guarded_hybrid` / `fast_hybrid` | `100.0% (48/48)` | `77.08%` | `70.37% (19/27)` | `100.0%` | `64.58%` | `0` | `0.82ms` (`fast_hybrid`) |

- **Omega Enhancement Suite (`tests/fixtures/omega_enhancement_eval.json`, 29 cases):**
  - `deterministic`: **`29/29 (100.0%)`** (`p50=52.00ms` post-final edit in `task-1570`).
  - `fast_hybrid` (live LFM3 in `task-1355`): **`29/29 (100.0%)`** (`p50=48.68ms`).
- **Starter Unseen QA Suite (`scripts/eval_human_speech.py --eval-json tests/fixtures/unseen_eval_template.json`):**
  - **`4/4 (100.0%)`** across `intent`, `plan`, `exec`, `side_effect`, and `complete_task` (`0` unintended, `0` missing).

---

## 2. Specific Case Investigations & Fixes
- **`BH2-035` (`"Reminder 15 minute ki jagah 45 minute pehle kar do."`):** Fixed replacement-offset precedence in [`backend/app/planning/datetime_resolver.py`](../../backend/app/planning/datetime_resolver.py) (`extract_reminder_offset_minutes`) so Hinglish/Hindi/English replacement markers (`ki jagah`, `ke bajay`, `nahi`/`not`, `instead of`, `rather than`) extract the updated offset (`45`), raising `holdout_v2_48` deterministic/hybrid intent accuracy to `100.0% (48/48)` (verified in `task-1355`, `task-1570`, and `test_bh2_035_offset_correction_and_bh_058_ambiguous_pronoun_with_llm`).
- **`BH-058` (`"Message him on WhatsApp that the groceries have arrived"`):** Fixed two hybrid-arbitration holes in [`backend/app/intelligence/llm_adapter.py`](../../backend/app/intelligence/llm_adapter.py): (a) preventing `not is_superset` from replacing unresolved pronoun clarifications with `intent_confirmation`, and (b) blocking local LLM guesses of unmentioned contact names when the deterministic parser identified an unresolved pronoun (`det_rec in pronoun_recs` and LLM recipient tokens absent from user text).
- **`sec10_06` (`"Create three tasks, move the second one to Friday and delete the first."`):** Remaining `frozen_116` deterministic/hybrid miss (`115/116`); positional multi-record intra-utterance mutations remain explicitly unsupported in the deterministic planner cleanly rather than guessing list indices.

---

## 3. Live Latency & Resource Measurements (`task-1355` & `task-1570`)
- **`llama-server.exe` startup:** `2486.21ms`, steady-state RSS `1897.91 MB` (`task-1355`).
- **`lfm3_planning` (n=10, live CPU):** `p50=5775.61ms`, `p95=7032.37ms`, `max=7032.37ms`.
- **`speech_decode_transcribe` (Faster-Whisper Small, n=4 synthetic MP3 clips):** `p50=3854.65ms` (`task-1355`) / `2835.54ms` (`task-1570`).
- **Concurrent `/api/v1/health` during AI + STT load:** `261` samples, `p50=5.31ms`, `p95=8.18ms`, `all_200=True` (`task-1355`); `72` samples, `p50=4.41ms`, `all_200=True` (`task-1570`).
- **Deterministic endpoints (`task-1570`):** `cold_app_startup` `p50=1410.61ms`, `warm_app_startup` `p50=205.89ms`, `deterministic_route_plan` `p50=12.70ms`, `retrieval` `p50=14.89ms`, `approval` `p50=21.50ms`, `execution` `p50=31.41ms`, `undo` `p50=17.56ms`.

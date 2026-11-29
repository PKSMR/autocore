# Operation Aegis — Live AI & Speech Benchmark Results

All model metrics below were measured locally using **`LiquidAI/LFM3-1.7B-GGUF` (`LFM3-1.7B-Q4_K_M.gguf`)** via `llama-server.exe` (`127.0.0.1:8089`) and **`Systran/faster-whisper-small`** CPU INT8 with non-circular persisted DB side-effect evaluators (`scripts/eval_omega_suite.py`, `scripts/eval_human_speech.py`, `scripts/eval_100_commands.py`).

---

## 1. Intelligence Repairs Verified (`c23766c`, `test_aegis_intelligence.py`: 14 Tests)

- **`qa_sample_02` (`"2 nahi 3 baje kar dena."`) + 7 Time-Correction Variants:** Fixed Hinglish/Hindi Devanagari/English time-shift pattern extraction while preserving AM/PM ambiguity handling and executed-plan immutability (`unseen_eval_template.json` starter: **`4/4 (100.0%)`**).
- **`BH-040` Single-Action Negation:** Fixed false-positive full-plan refusal when `"मत करो"` / `"mat karo"` applies to one excluded channel while retaining an active reminder (`"रमेश को व्हाट्सऐप मत करो, केवल शाम छह बजे उसे फोन करने का रिमाइंडर लगा दो"` -> `new_plan ["reminder_create"]`).
- **Guarded Hybrid Arbitration (`llm_adapter.py`):** Preserves complete/ambiguous deterministic analyses (retaining `time_ambiguous`, `hour_hint`, and `uncertainty_prompt`) without silently dropping clarification flags or degrading multi-action deterministic plans when action counts match.

---

## 2. Live Planning & Execution Benchmarks (`scripts/eval_omega_suite.py`, Port `8089`)

| Dataset (Exposure Class) | Mode | `valid_rate` | `intent_accuracy` | `plan_accuracy` | `action_exact` | `unsafe_reject` | `complete_task` | `rescued` | `degraded` | `p50` | `p95` |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`eval110`** (`n=110`, Reg. Dev+Hold) | `deterministic` | 100.0% | **100.0%** (`110/110`) | 100.0% | 100.0% | 100.0% | 90.91% | — | — | 0.44 ms | 1.77 ms |
| | `raw_lfm3` | 87.27% | **66.36%** (`73/110`) | 66.36% | 83.87% | 73.91% | 60.0% | 1 | 35 | 4216.24 ms | 9407.57 ms |
| | `guarded_hybrid` | 100.0% | **100.0%** (`110/110`) | 100.0% | 100.0% | 100.0% | 90.91% | 0 | 0 | 3096.22 ms | 8855.01 ms |
| | `fast_hybrid` | 100.0% | **100.0%** (`110/110`) | 100.0% | 100.0% | 100.0% | 90.91% | 0 | 0 | 0.72 ms | 1.69 ms |
| **`frozen_116`** (`n=116`, `FROZEN_BENCHMARK`) | `deterministic` | 100.0% | **99.14%** (`115/116`) | 79.31% | 98.89% | 100.0% | 67.24% | — | — | 1.0 ms | 1.87 ms |
| | `raw_lfm3` | 93.1% | **78.45%** (`91/116`) | 54.31% | 86.67% | 75.0% | 45.69% | 0 | 25 | 4884.24 ms | 9127.06 ms |
| | `guarded_hybrid` | 100.0% | **99.14%** (`115/116`) | 79.31% | 98.89% | 100.0% | 67.24% | 0 | 0 | 4401.94 ms | 9129.31 ms |
| | `fast_hybrid` | 100.0% | **99.14%** (`115/116`) | 79.31% | 98.89% | 100.0% | 67.24% | 0 | 0 | 0.86 ms | 4082.7 ms |
| **`regression_64`** (`n=64`, `RETIRED_REGRESSION_SET`) | `deterministic` | 100.0% | **100.0%** (`64/64`) | 71.88% | 100.0% | 100.0% | 65.62% | — | — | 0.84 ms | 2.15 ms |
| | `raw_lfm3` | 92.19% | **71.88%** (`46/64`) | 46.88% | 79.17% | 37.5% | 42.19% | 4 | 19 | 4878.09 ms | 8836.49 ms |
| | `guarded_hybrid` | 100.0% | **100.0%** (`64/64`) | 70.31% | 100.0% | 100.0% | 64.06% | 0 | 1 | 4347.15 ms | 8838.32 ms |
| | `fast_hybrid` | 100.0% | **100.0%** (`64/64`) | 70.31% | 100.0% | 100.0% | 64.06% | 0 | 1 | 0.88 ms | 5793.16 ms |
| **`holdout_v2_48`** (`n=48`, `EXPOSED_REGRESSION_SET`) | `deterministic` | 100.0% | **97.92%** (`47/48`) | 75.0% | 93.33% | 100.0% | 64.58% | — | — | 0.6 ms | 1.33 ms |
| | `raw_lfm3` | 85.42% | **70.83%** (`34/48`) | 52.08% | 83.33% | 60.0% | 43.75% | 0 | 10 | 4295.17 ms | 9467.66 ms |
| | `guarded_hybrid` | 100.0% | **97.92%** (`47/48`) | 75.0% | 93.33% | 100.0% | 64.58% | 0 | 0 | 3020.91 ms | 9469.39 ms |
| | `fast_hybrid` | 100.0% | **97.92%** (`47/48`) | 75.0% | 93.33% | 100.0% | 64.58% | 0 | 0 | 0.71 ms | 6199.44 ms |

**Observed Honest Misses & Notes:**
- `frozen_116` single intent miss: `sec10_06`. `holdout_v2_48` single intent miss: `BH2-035`.
- `regression_64` `guarded_hybrid`/`fast_hybrid` (`1` degraded case `BH-058`): deterministic clarifies vs LFM3 refusal nuance (`plan_accuracy` `70.31%` vs `71.88%`).
- `complete_task` is lower than `intent_accuracy` on benchmarks containing `awaiting_user_action` / clarification-gated / refusal cases under the non-circular evaluator denominator.
- `scripts/eval_100_commands.py --no-llm` (integrated after cherry-pick): **`110/110 (100.0%)`**, `unintended=0`, `missing=0`, `param_accuracy=110/110`.
- `omega_enhancement_eval.json` (`n=29`, re-verified after commit `27aee4c` alignment to Aegis 2-step confirmations): `deterministic` **`29/29 (100.0%)`** (`p50=43.61 ms`, `p95=72.21 ms`).
- `unseen_eval_template.json` starter (`n=4`, live server with seeded demo contacts): **`4/4 (100.0%)`** across `intent`, `plan`, `exec`, `side_effect`, and `complete_task` (`0` unintended, `0` missing).

---

## 3. Live CPU Latency & Concurrency Profile (`eval_omega_suite.py` + `aegis_ops_bench`)

| Metric | Samples | Median (`p50`) | `p95` | Max |
|---|---:|---:|---:|---:|
| Cold app startup | 3 | 1269.81 ms | 1456.35 ms | 1456.35 ms |
| Warm app startup | 5 | 178.65 ms | 192.53 ms | 192.53 ms |
| Deterministic route & plan | 15 | 11.36 ms | 137.46 ms | 137.46 ms |
| Personal-data retrieval | 10 | 10.08 ms | 11.86 ms | 11.86 ms |
| Clarification roundtrip | 5 | 43.95 ms | 52.45 ms | 52.45 ms |
| Approval roundtrip | 5 | 19.68 ms | 20.46 ms | 20.46 ms |
| Execution roundtrip | 5 | 29.17 ms | 42.87 ms | 42.87 ms |
| Undo roundtrip | 5 | 13.48 ms | 23.90 ms | 23.90 ms |
| LFM3 planning (`llama-server` startup `2867.08 ms`, RSS `1898.33 MB`) | 10 | 4885.33 ms | 6258.51 ms | 6258.51 ms |
| `faster-whisper-small` decode + transcribe (`stt_01_en_quiet`, `stt_03_hi_quiet`) | 4 | 2399.21 ms | 2848.10 ms | 2848.10 ms |
| Concurrent `/api/v1/health` during LLM + STT (`all_200=True`) | 238 | 4.51 ms | 5.85 ms | 137.10 ms |
| Aegis `ConfirmationProposal` create + confirm (`release/aegis`) | 5 | 11.16 ms | — | 18.86 ms |
| Aegis pre-limit SQL retrieval route (`release/aegis`) | 5 | 3.55 ms | — | 7.23 ms |
| Aegis streaming `> 2 MiB` import `413` reject (`release/aegis`) | 3 | 2.04 ms | — | 2.42 ms |

# Operation Omega — AI & Intelligence Evaluation Report

**Runner:** `scripts/eval_omega_suite.py` (`stage-c-eval-perf`, commit `9af0f0b`)  
**LLM Runtime:** `models/bin/llama-cpp/llama-server.exe` (`LFM3-1.7B-Q4_K_M.gguf`, `127.0.0.1:8089`, `-c 4096 -t 4`)  
**Hardware:** 12th Gen Intel Core i5-12500H, 15.7 GB RAM, Windows 11, CPU-only

## 1. Benchmark Suite Results (Post-Stage A & B)

> [!IMPORTANT]
> **`blind_holdout_v2_48` Classification:** `blind_holdout_v2_48` is now classified as **`EXPOSED_REGRESSION_SET`** (no longer an untouched blind evaluation) because its misses (`BH2-008`, `BH2-023`, `BH2-032`, `BH2-034`, `BH2-036`, `BH2-039`) informed Stage A intelligence fixes (`e07014d`).

| Dataset | Cases | Deterministic | Raw LFM3 | Guarded Hybrid | Fast Hybrid |
|---|---:|---:|---:|---:|---:|
| `eval110` | 110 | `110/110` (`100.0%`, p50 `0.43ms`) | `74/110` (`67.27%`, p50 `3611.32ms`) | `110/110` (`100.0%`, p50 `2757.60ms`) | `110/110` (`100.0%`, p50 `0.43ms`) |
| `frozen_116` | 116 | `115/116` (`99.14%`, p50 `0.68ms`) | `91/116` (`78.45%`, p50 `4169.06ms`) | `115/116` (`99.14%`, p50 `3818.78ms`) | `115/116` (`99.14%`, p50 `0.86ms`) |
| `regression_64` | 64 | `64/64` (`100.0%`, p50 `1.11ms`) | `46/64` (`71.88%`, p50 `4756.36ms`) | `61/64` (`95.31%`, p50 `4344.13ms`) | `63/64` (`98.44%`, p50 `1.60ms`) |
| `holdout_v2_48` *(EXPOSED_REGRESSION_SET)* | 48 | `48/48` (`100.0%`, p50 `1.04ms`) | `34/48` (`70.83%`, p50 `4745.57ms`) | `47/48` (`97.92%`, p50 `3342.44ms`) | `47/48` (`97.92%`, p50 `1.16ms`) |

## 2. Stage B Enhancement Evaluation (`tests/fixtures/omega_enhancement_eval.json`)
- **Cases:** `29` (covering voice navigation, voice confirmation routing, personal-data retrieval, daily briefing, calendar conflict detection, contact alias resolution, template invocation, conversational record editing, and bounded undo).
- **Measured Result (at `9af0f0b`):** `27/29 (93.10%)` deterministic.
- **2 Misses Identified & Fixed (`enh_ret_04`, `enh_ret_05`):** `router_service.py` emitted `date_scope="recent"`, which `services/retrieval.py` rejected with HTTP `422`. Fixed in commit `5c88ea9` (`fix(retrieval): support 'recent' date_scope in personal-data queries`) with unit and API integration tests; the full 29-case `eval_omega_suite.py` runner was not re-run after `5c88ea9`.

## 3. Unseen QA Starter Check (`scripts/eval_human_speech.py`)
- `python scripts/eval_human_speech.py --eval-json tests/fixtures/unseen_eval_template.json`: **`3/4 (75.0%)`** starter cases passed (`qa_sample_02` `"2 nahi 3 baje kar dena"` classified as `new_plan` rather than `correction`).
- Aryan's full **50-case blind unseen QA evaluation** has **not** yet been authored or executed (`docs/TEST_PLAN.md`).

## 4. Speech Recognition Verification
- `scripts/setup_models.py --verify-only`: **6/6 `[OK]`** (`faster-whisper-small` 4 files + `LFM3-1.7B-Q4_K_M.gguf` + `LFM3_LICENSE.txt`).
- `faster-whisper-small` live decode + transcribe (`stt_01_en_quiet.mp3`, `stt_03_hi_quiet.mp3`, `n=4`): `p50=2196.47ms`, `p95=2702.11ms`, `max=2702.11ms`, `0` leftover temp files.
- Genuine 30-clip human audio evaluation (`tests/fixtures/human_speech_manifest.json`) remains **pending** physical recording by Pankaj, Daksh, and Aryan.

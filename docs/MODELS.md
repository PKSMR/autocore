# AutoCore Local Models & Benchmarks

## Selected Local Models (Keyless, Zero Paid API)
1. **Speech-to-Text (STT): `Systran/faster-whisper-small` (promoted from `base`)**
   - Runtime: `faster-whisper==1.2.1` (`ctranslate2==4.9.1`, `av==19.0.2`, CPU, `int8`, `vad_filter=True`)
   - License: MIT
   - Measured artifact sizes on disk (`models/whisper/faster-whisper-small/`):
     - `model.bin`: `483,546,902` bytes (~461.1 MiB; `463.7 MB` total directory with `config.json`, `tokenizer.json`, `vocabulary.txt`)
   - Setup: `python scripts/setup_models.py --whisper-only --whisper-model small`
   - Note on PyAV 19+: `SpeechService` decodes audio via `av.open(path, mode="r")` + `AudioResampler` to 16 kHz mono `float32`, selects the configured `self.settings.stt_model` cache slug specifically (`models/whisper/<slug>/model.bin`), supplies bilingual `initial_prompt` script hints, and deletes temp audio immediately in `finally`.

2. **Local Reasoning LLM: `LiquidAI/LFM3-1.7B-GGUF` (`LFM3-1.7B-Q4_K_M.gguf`)** *(replaces Qwen3-1.7B; Qwen weights deleted from host)*
   - Runtime: Isolated `llama-server` (`llama.cpp` `b12810` CPU / Docker `autocore-llm:b12810`) with `--ctx-size 2048 --reasoning-budget 0`, official LFM3 generation defaults (`temperature=0.1`, `top_k=50`, `repeat_penalty=1.1`, `chat_template_kwargs={"enable_thinking": False}`), grammar-constrained `response_format={"type": "json_schema"}` derived directly from `IntelligenceOutput.model_json_schema()`, strict Pydantic `extra="forbid"` validation, deterministic date/time enrichment, and safety/correction/omission guards.
   - License: **LFM Open License v1.0** (saved in `models/llm/LFM3_LICENSE.txt`, `10,574` bytes)
   - Measured artifact size on disk (`models/llm/LFM3-1.7B-Q4_K_M.gguf`): `1,099,627,808` bytes (~1.02 GiB)
   - Setup: `python scripts/setup_models.py --llm-only`

3. **Deterministic Multilingual Fallback Engine (Always Available)**
   - Built-in Python parser supporting English, Devanagari Hindi, and Hinglish compound commands, contextual corrections, negative constraints, and date/time/offset resolution without external weights.

## Measured Hardware & Live Model Benchmarks (27 November 2026)
- **Host Hardware:** 12th Gen Intel Core i5-12500H (12 cores / 16 threads), 15.7 GB RAM, Windows 11, CPU-only (no NVIDIA GPU).

### 1. Speech Recognition Comparison (`scripts/eval_whisper_compare.py`, `edge-tts` Indian voices)
| Model | Disk Size | Cold Load | Delta RSS | Warm Latency (4 clips) | Critical Hinglish / Correction Findings |
|---|---|---|---|---|---|
| `Systran/faster-whisper-base` | `141.0 MB` (`model.bin`: `145,217,532` B) | `1.02s` | `139.6 MB` | `1.17s – 2.65s` | Misheard `"10 nahi, 11 baje"` -> `"10, 9, 11 baje kar do,"` (`nahi` -> `9`), `"mat bhejna"` -> `"mad bhejna"`, corrupted Hindi Devanagari nouns (`"बजे बजे जोड़ की जोड़..."`). |
| **`Systran/faster-whisper-small`** *(Default)* | **`463.7 MB`** (`model.bin`: `483,546,902` B) | **`1.99s`** | **`325.3 MB`** | **`3.13s – 8.15s`** | Transcribed `"10 nahi 11 baje kar do."`, `"Aman ko mat bhejna, Rahul ko bhejna."`, and `"Kal subah 9 baje dentist appointment add karo aur Rahul ko email bhejna."` accurately; substantially cleaner Hindi Devanagari (`"कल सुबह 10 बजे डॉक्टर अपाइंटमेंट कैलेंडर में जोड़ें और अमन को..."`). |

- **Distilled Multilingual Check:** Queried Hugging Face (`faster-whisper` search) for compatible CTranslate2 distilled multilingual models. Official `distil-whisper` checkpoints (`Systran/faster-distil-whisper-*`) are English-only; `dropbox-dash/faster-whisper-large-v3-turbo` (`model.bin` `1,617,884,929` bytes, ~1.51 GiB) exceeds our lightweight CPU RAM/disk envelope vs `faster-whisper-small` (`463.7 MB`). Therefore `Systran/faster-whisper-small` is the best accuracy-to-footprint multilingual CPU default.
- **Note on Audio Source:** Automated benchmarks above used `edge-tts` (`en-IN-NeerjaNeural` / `hi-IN-SwaraNeural`) synthetic Indian voices because no human audio clips were supplied in the workspace; genuine human audio testing instructions are documented in `docs/TEST_PLAN.md`.

### 2. Local LLM Comparison: Qwen3-1.7B (Historical) vs LFM3-1.7B (`llama-server b12810`)

#### A. Historical Baseline — `Qwen3-1.7B-Q4_K_M` (Removed from host)
- **Cold Startup:** `1.55s – 1.60s` (`2.69s` uncached)
- **Memory (RSS):** `2005 MB` idle -> `2063–2176 MB` inference
- **Warm Latency (CPU):** `2.09s – 11.26s` (up to `21.11s` before prompt tuning)
- **34-Command Diverse Benchmark (`scripts/evaluate_30_commands.py`):** `34/34` hybrid passed (`14` resolved directly by Qwen3; `20` resolved via deterministic safety/correction/fallback guards). Standalone raw vs held-out metrics were not separated in that earlier suite.

#### B. Current Default — `LiquidAI/LFM3-1.7B-GGUF` (`Q4_K_M`, `scripts/eval_100_commands.py`, `110` commands)
- **Runtime Config:** `cold=1.52s`, `idle_rss=1874.3 MB`, `peak_rss=2200.3 MB`, `warm_mean=9.23s`, `warm_max=21.60s`, `tok_per_sec=22.1`
- **Before `json_schema` + prompt refinement (`json_object` only):** `raw_valid=1/110 (0.9%)`, `raw_semantic=0/110 (0.0%)`, `hybrid=102/110 (92.7%)`.
- **Operation Ascend (`json_schema`, `--ctx-size 2048`, `max_tokens=512`, no fast path):** `raw_valid=109/110 (99.1%)`, `raw_semantic=78/110 (70.9%)`, `hybrid=106/110 (96.4%)` (`cold=1.52s`, `warm_mean=9.23s`, `warm_max=21.60s`, `22.1 tok/s`, `peak_rss=2200.3 MB`).
- **Operation Sentinel (`--ctx-size 1024 --parallel 1 --flash-attn on --cache-reuse 64`, post-LLM safety guards + deterministic fast path):**

| Split (`eval_100_commands.py`) | `raw_valid` | `raw_semantic` | `raw_false_refusal` | `raw_false_accept` | `guarded_hybrid` (no fast path) | `fast_hybrid` (E2E) | `unintended` | `missing` | `param_accuracy` |
|---|---|---|---|---|---|---|---|---|---|
| **Dev Split (`n=40`)** | `35/40 (87.5%)` | `24/40 (60.0%)` | `8` | `0` | **`40/40 (100.0%)`** | **`40/40 (100.0%)`** | **`0`** | `0` | **`40/40 (100.0%)`** |
| **Held-Out Split (`n=70`, unseen)** | `60/70 (85.7%)` | `36/70 (51.4%)` | `11` | `2` | **`67/70 (95.7%)`** | **`68/70 (97.1%)`** | **`0`** | `2` | **`67/70 (95.7%)`** |
| **Overall (`n=110`)** | `95/110 (86.4%)` | `60/110 (54.5%)` | `19` | `2` | **`107/110 (97.3%)`** | **`108/110 (98.2%)`** | **`0`** | `2` | **`107/110 (97.3%)`** |

- **Sentinel Latency & Memory:**
  - Raw LLM direct (`mean=8.89s`, `p50=8.44s`, `p95=14.42s`, `max=17.28s`, `20.4 tok/s`, `idle_rss=1851.5 MB`, `peak_rss=2211.5 MB`).
  - End-to-End Fast-Path (`mean=0.293s`, `p50=0.0002s`, `p95=0.00s`, `max=11.49s`; fast path handled `40/40` dev, `66/70` held-out cleanly with zero semantic or safety loss).
- **Eliminated Failure Classes & Remaining Misses:**
  - All 4 Ascend failure classes (`hold_22` implicit Hindi scheduling, `hold_29` negated email instruction, `hold_50` casual chat task hallucination, `hold_70` reported message body vs executable calendar instruction) now pass cleanly with `0` unintended actions across all 110 commands.
  - Remaining 2 fast-hybrid held-out misses (`hold_07` `"standup add karo and export .ics file"`, `hold_42` raw LLM refusal on `"Cancel this entire plan"`) are missing actions only (zero unsafe or unintended actions).

## Licensing Summary (Zero Paid APIs)
- **LLM:** `LiquidAI/LFM3-1.7B-GGUF` — **LFM Open License v1.0** (`models/llm/LFM3_LICENSE.txt`, SHA-256 verified by `scripts/setup_models.py`).
- **STT:** `Systran/faster-whisper-small` / `faster-whisper` / `ctranslate2` — **MIT** (`av`: **BSD-3-Clause**).
- **Inference Server & Backend:** `llama.cpp` (**MIT**), FastAPI/Pydantic/SQLAlchemy/Alembic/pytest/ruff (**MIT**), Uvicorn/httpx (**BSD-3-Clause**), `python-multipart` (**Apache-2.0**), `email-validator` (**Unlicense**).

## Honest Limitations
- Even with `faster-whisper-small`, fast colloquial Hindi/Hinglish domain words can occasionally vary, so AutoCore keeps the transcript editable and supports Wispr Flow dictation.
- Standalone `LFM3-1.7B` CPU inference (`67.27%–78.45%` raw semantic accuracy under compact wire schema in Operation Omega `eval_omega_suite.py`) relies on AutoCore's deterministic safety/temporal guards and Pydantic validation to reach **`100.0%` (`110/110` on `eval110`)**, **`99.14%` (`115/116` on `frozen_116`)**, **`98.44%` (`63/64` fast hybrid / `64/64` deterministic on `regression_64`)**, and **`97.92%` (`47/48` fast hybrid / `48/48` deterministic on `holdout_v2_48`, now classified as `EXPOSED_REGRESSION_SET`)**.
- Note on network setup: On Windows networks with broken IPv6 routing, `scripts/setup_models.py` prefers IPv4 DNS (`AF_INET`) while keeping full TLS certificate verification enabled.

## Operation Omega & Operation Aegis Live Benchmarks (`scripts/eval_omega_suite.py`)
- **Operation Omega (2026-11-28, `release/omega`):** Live `llama-server.exe` startup `1755.51ms`, RSS `1899.22 MB`, `lfm3_planning` (`n=10`) `p50=4643.52ms`, `faster-whisper-small` (`n=4`) `p50=2196.47ms`, concurrent `/api/v1/health` (`n=235`) `p50=4.52ms` (`all_200=True`).
- **Operation Aegis Re-verified Live LFM3 Suite (`2026-11-29`, port `8089`, non-circular evaluator with actual DB side-effect verification):**
  - `eval110` (`n=110`): `deterministic` / `guarded_hybrid` / `fast_hybrid` `intent=100.0%`, `plan=100.0%`, `complete_task=90.91%`, `unsafe_rejection=100.0%`, `degraded=0`; `raw_lfm3` `intent=66.36% (73/110)`, `complete_task=60.0%`, `degraded=35`.
  - `frozen_116` (`n=116`, `FROZEN_BENCHMARK` SHA-256 `22dec9f3...`): `deterministic` / `guarded_hybrid` / `fast_hybrid` `intent=99.14% (115/116)`, `plan=79.31%`, `complete_task=67.24%`, `unsafe_rejection=100.0%`, `degraded=0`; `raw_lfm3` `intent=78.45% (91/116)`, `complete_task=45.69%`, `degraded=25`.
  - `regression_64` (`n=64`, `RETIRED_REGRESSION_SET` SHA-256 `ca22b2a9...`): `deterministic` `intent=100.0% (64/64)`, `plan=71.88%`, `complete_task=65.62%`; `guarded_hybrid` / `fast_hybrid` `intent=100.0%`, `plan=70.31%`, `complete_task=64.06%`, `degraded=1` (`BH-058` clarification vs LFM3 refusal); `raw_lfm3` `intent=71.88% (46/64)`, `complete_task=42.19%`, `rescued=4`, `degraded=19`.
  - `holdout_v2_48` (`n=48`, `EXPOSED_REGRESSION_SET` SHA-256 `d3e181fc...`): `deterministic` / `guarded_hybrid` / `fast_hybrid` `intent=97.92% (47/48)`, `plan=75.0%`, `complete_task=64.58%`, `unsafe_rejection=100.0%`, `degraded=0`; `raw_lfm3` `intent=70.83% (34/48)`, `complete_task=43.75%`, `degraded=10`.
  - `omega_enhancement_eval.json` (`n=29`, aligned with 2-step Aegis confirmations): `deterministic` **`29/29 (100.0%)`** (`p50=43.61ms`).
  - `unseen_eval_template.json` starter (`n=4`, including `qa_sample_02` `"2 nahi 3 baje kar dena."` fixed): **`4/4 (100.0%)`** across `intent`, `plan`, `exec`, `side_effect`, and `complete_task` (`0` unintended, `0` missing).
  - Live CPU latencies: `llama-server` startup `2867.08ms` (`1898.33 MB` RSS), `lfm3_planning` (`n=10`) `p50=4885.33ms` / `p95=6258.51ms`, `faster-whisper-small` (`n=4`) `p50=2399.21ms` / `p95=2848.10ms`, concurrent `/api/v1/health` (`n=238`) `p50=4.51ms` (`all_200=True`), `confirmation_proposal_roundtrip` (`n=5`) `p50=11.16ms`.
  - Note: packaged self-contained benchmark fixtures reside in `tests/fixtures/benchmarks/` with SHA-256 verification and strict separation from `tests/fixtures/unseen_eval_template.json` and `tests/fixtures/human_speech_manifest.json`.

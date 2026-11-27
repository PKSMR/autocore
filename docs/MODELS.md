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
- **Before `json_schema` + prompt refinement (`json_object` only):** `raw_valid=1/110 (0.9%)`, `raw_semantic=0/110 (0.0%)` (due to emitting action names inside `"kind"` and full language names like `"english"`), `hybrid=102/110 (92.7%)`.
- **After `json_schema` grammar constraint + Dev-only prompt refinement:**

| Split (`eval_100_commands.py`) | `raw_valid` | `raw_semantic` (no fallback) | `raw_false_refusal` | `raw_false_accept` | Fallback Frequency | Final Hybrid Accuracy | Param Accuracy |
|---|---|---|---|---|---|---|---|
| **Dev Split (`n=40`)** | `40/40 (100.0%)` | `30/40 (75.0%)` | `0` | `0` | `15/40 (37.5%)` | **`40/40 (100.0%)`** | **`40/40 (100.0%)`** |
| **Held-Out Split (`n=70`, unseen)** | `69/70 (98.6%)` | `48/70 (68.6%)` | `0` | `2` | `30/70 (42.9%)` | **`66/70 (94.3%)`** | **`66/70 (94.3%)`** |
| **Overall (`n=110`)** | **`109/110 (99.1%)`** | **`78/110 (70.9%)`** | **`0`** | **`2`** | **`45/110 (40.9%)`** | **`106/110 (96.4%)`** | **`106/110 (96.4%)`** |

- **Honest Failure Analysis on the 4 Held-Out Hybrid Misses:**
  1. `hold_22` (implicit Hindi `"डॉक्टर के पास जाना है"` without `"अपॉइंटमेंट"`/`"कैलेंडर"`): omitted `calendar_create_event`, emitted `whatsapp_prepare` only.
  2. `hold_29` (`"email mat bhejna, sirf reminder..."`): LFM3 still included `email_draft` alongside `calendar_create_event` and `reminder_create`.
  3. `hold_50` (`"Tell me a Hindi joke"`): LFM3 mapped general chitchat to `task_create` (`raw_false_accept`).
  4. `hold_70` (`"Aman ko WhatsApp par message prepare karo ki kal 10 baje clinic jana hai"`): LFM3 also created `calendar_create_event` from content inside the requested WhatsApp message.

## Honest Limitations
- Even with `faster-whisper-small`, fast colloquial Hindi/Hinglish domain words can occasionally vary, so AutoCore keeps the transcript editable and supports Wispr Flow dictation.
- Standalone `LFM3-1.7B` CPU inference (`70.9%` raw semantic accuracy) requires `AutoCore`'s hybrid Pydantic validation, deterministic safety/correction pre-checks, and omission guards to reach `94.3%` held-out (`96.4%` overall) accuracy and `100%` safety refusal on dangerous commands.
- Note on network setup: On Windows networks with broken IPv6 routing, `scripts/setup_models.py` prefers IPv4 DNS (`AF_INET`) while keeping full TLS certificate verification enabled.

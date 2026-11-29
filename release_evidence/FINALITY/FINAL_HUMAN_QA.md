# AutoCore — Final Human & Physical Hardware QA Scope (`Operation Finality`)

**Release Branch:** `release/finality`  
**Honesty Standard:** Zero human recordings, physical hardware tests, or unseen human QA evaluations were fabricated or simulated as human runs in this automated engineering environment.

---

## Automated Pre-Requisites Completed Cleanly
- `scripts/setup_models.py --verify-only`: **6/6** SHA-256 checksums `[OK]` (`faster-whisper-small` + `LFM3-1.7B-Q4_K_M.gguf` + `LFM3_LICENSE.txt`).
- `scripts/eval_human_speech.py --eval-json tests/fixtures/unseen_eval_template.json`: **4/4 (100.0%)** across `intent`, `plan`, `exec`, `side_effect`, and `complete_task` (`0` unintended, `0` missing).
- Synthetic Indian-English & Hindi STT pipeline (`faster-whisper-small` via PyAV `19.0.2` on `edge-tts` MP3 fixtures): `status="transcription_successful"`, `0` leftover `autocore_stt*` temp files.

---

## Remaining Physical / Human Verification Items (`Unperformed` / `CONDITIONAL_GO`)
These items require physical human participants, live OS hardware/assistive tools, or target cloud hardware and remain explicitly open for Pankaj, Daksh, and Aryan per [`docs/HUMAN_QA_CHECKLIST.md`](../../docs/HUMAN_QA_CHECKLIST.md):

1. **30-Clip Genuine Human Audio Benchmark (`tests/fixtures/human_speech_manifest.json`):**
   - 10 natural voice recordings each from Pankaj, Daksh, and Aryan across English, Hindi Devanagari, Hinglish, quiet/noisy/rapid conditions, critical tokens, negations, and spoken corrections (`python scripts/eval_human_speech.py --audio-manifest tests/fixtures/human_speech_manifest.json`).
2. **Aryan's 50-Case Blind Unseen QA Evaluation (`tests/fixtures/unseen_eval_template.json`):**
   - Independent author-separated 50-case evaluation per category quotas in `authoring_rules`.
3. **Physical Browser Microphone Capture & Permission-Denial Recovery:**
   - Live workstation mic recording, Append/Replace prompt, Cancel hardware track stop (`MediaStreamTrack.stop()`), and OS/browser `NotAllowedError` recovery.
4. **Physical Wispr Flow Desktop Dictation:**
   - Real OS hotkey dictation into Home composer (`<textarea>`), multiline newline preservation, partial substring replacement, `input_source == "wispr_flow"` history attribution.
5. **Physical Assistive-Technology Screen Readers:**
   - NVDA on Windows (Edge/Chrome) and VoiceOver on macOS (Safari/WebKit) across all 7 hash routes, skip link, modal `inert` trapping, and `<span lang="hi">` pronunciation.
6. **Physical PWA Installation & Offline App Shell Launch:**
   - Chrome/Edge desktop and Android PWA install prompt + standalone launch check.
7. **Native ARM64 Cloud VM Runtime Check:**
   - OCI Always Free Ampere A1 `arm64` image build/runtime verification (`llama-server` ARM64 binary SHA-256 verified in `backend/Dockerfile.llm`; Windows x64 host verified `amd64` only).

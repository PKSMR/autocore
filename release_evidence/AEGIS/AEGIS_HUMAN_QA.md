# Operation Aegis — Human & Physical Hardware QA Boundary Report

**Policy:** No physical-device, human-voice, or independent human-authored blind QA claim is fabricated or substituted with synthetic TTS (`edge-tts`) or developer regression suites. All remaining manual hardware checks live in [`docs/HUMAN_QA_CHECKLIST.md`](../../docs/HUMAN_QA_CHECKLIST.md).

---

## Pending Physical / Team Prerequisites

| Item | Required Action & Owner | Automated Pre-Check Status |
|---|---|---|
| `AEG-H01` — 30 Genuine Human Audio Clips | Record `10` clips each from **Pankaj**, **Daksh**, and **Aryan** into `tests/fixtures/human_audio/` covering English, Devanagari Hindi, Hinglish, quiet/noisy/rapid conditions (`scripts/eval_human_speech.py --audio-manifest tests/fixtures/human_speech_manifest.json`). | `30` manifest slots verified intact (`human_speech_manifest.json`); live `faster-whisper-small` tested on synthetic clips only (`2399.21 ms` p50). |
| `AEG-H02` — Independent 50-Case Blind QA | **Aryan** expands `tests/fixtures/unseen_eval_template.json` to `50` novel unseen phrasings without reading parser/prompt internals and runs `scripts/eval_human_speech.py`. | Starter `4/4 (100.0%)` passes cleanly after `qa_sample_02` fix + non-circular evaluator repair (`test_evaluator_integrity.py`). |
| `AEG-H03` — Physical Wispr Flow & Browser Mic | Live desktop dictation (`input_source="wispr_flow"`) + real browser microphone `Allow`/`Deny`/Cancel flow + temp audio zero-retention check. | Unit & Playwright UI flows verified; OS-level desktop dictation hotkey and hardware mic pending physical test. |
| `AEG-H04` — Screen Readers & Desktop/Mobile PWA Install | **NVDA** (Windows), **VoiceOver** (macOS), physical 200% zoom, and standalone desktop/mobile PWA installability (`beforeinstallprompt`). | `@axe-core/playwright` WCAG 2.2 AA (`0` violations) & `320px` reflow verified in Chromium/Edge/WebKit; live AT walkthrough pending human test. |
| `AEG-H05` — Native ARM64 VM Runtime | Verify `backend/Dockerfile.llm` (`arm64` binary) and `docker compose` on an ARM64 VM (e.g., OCI Ampere A1) before cloud demo hosting. | Windows x64 `amd64` Docker protected & ordinary stacks verified; native ARM64 untested on this host. |

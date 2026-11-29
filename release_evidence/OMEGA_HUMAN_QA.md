# Operation Omega — Human & Physical QA Status

**Rule:** Headless automated checks cannot substitute for physical hardware, real human voices, or assistive-technology walkthroughs. Every item below was **NOT** executed in this headless Operation Omega session and remains **PENDING** human execution per [`docs/HUMAN_QA_CHECKLIST.md`](../docs/HUMAN_QA_CHECKLIST.md).

| ID | Verification Item | Status | Artifact / Procedure |
|---|---|---|---|
| `HQA-01` | **30 Genuine Human Audio Recordings** (`10` each from Pankaj, Daksh, Aryan across EN/HI/Hinglish, quiet/noisy/rapid) | **PENDING** | `tests/fixtures/human_speech_manifest.json` + `scripts/eval_human_speech.py --audio-manifest` |
| `HQA-02` | **Aryan's 50-Case Blind Unseen QA Evaluation** (authored independently from parser/prompts) | **PENDING** | `tests/fixtures/unseen_eval_template.json` (`3/4` starter cases pass; full 50-case set unauthored) |
| `HQA-03` | **Physical Wispr Flow Desktop Dictation** (EN, Hinglish, Devanagari, inline edit, `input_source="wispr_flow"`) | **PENDING** | `docs/HUMAN_QA_CHECKLIST.md` #3 |
| `HQA-04` | **Physical Browser Microphone Capture** (permission allow/block, Append/Replace, Cancel cleanup) | **PENDING** | `docs/HUMAN_QA_CHECKLIST.md` #2 |
| `HQA-05` | **Physical NVDA (Windows) & VoiceOver (macOS) Screen-Reader Walkthroughs** | **PENDING** | `docs/HUMAN_QA_CHECKLIST.md` #7, #8 |
| `HQA-06` | **Physical Mobile/Desktop PWA Install** (`beforeinstallprompt` / standalone launch) | **PENDING** | `docs/HUMAN_QA_CHECKLIST.md` + `manifest.webmanifest` / `sw.js` |
| `HQA-07` | **Native ARM64 Runtime Validation** (`docker compose --profile local-llm up --build` on Ampere A1) | **PENDING** | `docs/DEPLOYMENT.md` Option 3 |

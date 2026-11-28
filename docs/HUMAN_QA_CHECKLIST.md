# AutoCore — Executable Team Human Verification Checklist

**Rule:** Never mark any item `[x]` until a human team member physically executes the step on real hardware and saves the referenced evidence artifact.

---

## Pre-Check: Start Clean Local Stack with Models Enabled
```bash
python scripts/setup_models.py --verify-only
docker compose --profile local-llm up --build -d --wait
# Or protected single-user demo mode:
# AUTOCORE_DEMO_ACCESS_TOKEN=<strong-random-token> docker compose -f docker-compose.yml -f docker-compose.protected.yml --profile local-llm up --build -d --wait
curl http://127.0.0.1:8000/api/v1/capabilities
```
**Expected outcome:** All 6 model/license SHA-256 checks report `[OK]`, containers report `Healthy`, and `/api/v1/capabilities` shows `"llm": {"state": "ready"}` and `"deterministic_fallback_available": true`.

---

## 1. Record 30 Genuine Speech Clips Across 3 Speakers (`Pankaj`, `Daksh`, `Aryan`)
- **Action:** Record `10` WAV/WebM clips per speaker matching the exact prompts and acoustic conditions (`quiet_room`, `fan_noise`, `rapid_cadence`, `background_chatter`) in [`tests/fixtures/human_speech_manifest.json`](../tests/fixtures/human_speech_manifest.json), saving files under `tests/fixtures/human_audio/` (gitignored).
- **Command:**
  ```bash
  python scripts/eval_human_speech.py --audio-manifest tests/fixtures/human_speech_manifest.json --out docs/human_audio_results.json
  ```
- **Expected outcome:** Exit code `0`; prints per-clip Whisper transcription latency, critical token fidelity (`>= 85%`), exact intent accuracy, and leaves `0` temporary files in container `/tmp` (`docker exec autocore-backend sh -c "ls -1 /tmp | grep autocore_stt || true"`).
- **Evidence to collect:** `docs/human_audio_results.json` (gitignored/review copy without private voices if sensitive) + terminal summary log.

## 2. Actual Browser Microphone Permission & Live Speech Capture
- **Action:** Open `http://127.0.0.1:8000/#/home` in desktop Chromium/Edge, click **Record voice**, accept browser microphone prompt (`Allow`), speak `"Kal subah 10 baje doctor appointment add karo aur Aman ko WhatsApp par bata do"`, and click **Stop**. Also test denying microphone permission cleanly (`Block`).
- **Expected outcome:** Recording indicator transitions live cleanly, editable transcript box populates after Faster-Whisper STT without clipping or losing prior draft unless **Replace** is chosen, and denied permission displays an accessible inline error alert without crashing.
- **Evidence to collect:** Screenshot of populated editable transcript banner + STT language tag.

## 3. Physical Wispr Flow Dictation Test
- **Action:** Focus the **Your instruction** `<textarea>` on `#/home`, enable the **Wispr Flow** input mode toggle, trigger OS-level Wispr Flow hotkey dictation across English, Hinglish (`"Parso shaam paanch baje dentist visit"`), and Hindi Devanagari, edit text inline (verify Enter creates a newline rather than accidental auto-submit), then click **Review my plan**.
- **Expected outcome:** Multi-line editing behaves normally; submission tags `input_source: "wispr_flow"`; Whisper auto-transcription does NOT override or erase Wispr Flow dictated text unless mic capture is explicitly triggered afterward.
- **Evidence to collect:** Timestamped screenshot + Wispr Flow vs Whisper source tag check.

## 4. Multilingual Live Accuracy Check (Hindi, Hinglish & English)
- **Action:** Speak/dictate at least 1 command per language:
  - English: `"Schedule cardiology follow-up tomorrow at 3 PM and remind me 30 minutes before"`
  - Hinglish: `"Aaj raat 9 baje dawai lene ka reminder lagao, Rahul ko mat bhejna"`
  - Hindi Devanagari: `"कल सुबह आठ बजे योग कक्षा जोड़ें और पंद्रह मिनट पहले रिमाइंडर सेट करें"`
- **Expected outcome:** Structured actions, dates/times in `Asia/Kolkata`, dependencies (`-30m`), and negative recipient exclusions render accurately on action cards.

## 5. Noisy-Room Speech Resilience Test
- **Action:** Record or speak `hum_03`, `hum_04`, `hum_10`, `hum_17`, `hum_23`, `hum_29` with ceiling fan or ambient room chatter.
- **Expected outcome:** VAD filter avoids infinite silence loops; if background noise corrupts a word, the review/edit banner allows manual correction before **Review my plan** without executing any unintended actions.

## 6. Live Multi-Turn Contextual Corrections & Approval Invalidation
- **Action:**
  1. Submit `"Kal Rahul ke saath 10 AM meeting add karo, 30 min pehle reminder aur Aman ko WhatsApp bata do"`.
  2. Click **Approve all pending** (do NOT execute yet).
  3. Submit contextual correction `"10 nahi, 11 baje kar do"`.
  4. Verify stale approvals are invalidated, **Run approved actions** is blocked until re-approved, plan increments `v1 -> v2`, and both dependent reminder (`10:30 AM`) and WhatsApp template (`11:00 AM`) update cleanly.
- **Expected outcome:** No side effect executes until fresh explicit approval on `v2`.

## 7. Screen-Reader Check — NVDA (Windows)
- **Action:** Start NVDA on Windows with Microsoft Edge/Chrome, navigate `#/home` -> `#/contacts` -> `#/calendar` -> `#/settings`, trigger a validation error, resolve an AM/PM clarification modal/card, execute a WhatsApp draft, and click **Copy message** twice.
- **Expected outcome:** Landmarks (`banner`, `navigation`, `main`), skip link, heading hierarchy (`h1` -> `h2`), `aria-live` status announcements (`DueReminderBanner` / copy confirmation / speech notice), modal focus trap + `inert` background, and truthful `"Prepared — awaiting your action"` status read clearly without unlabeled buttons.
- **Evidence to collect:** NVDA Speech Viewer log file.

## 8. Screen-Reader Check — VoiceOver (macOS, Where Available)
- **Action:** On macOS Safari/WebKit (`Cmd+F5`), repeat skip-link (`Tab` -> `Enter`), modal opening/closing (`Esc` returns focus to trigger), and keyboard approval flow.
- **Expected outcome:** Skip link focuses `<main id="main-content">` reliably in WebKit/VoiceOver (`onMouseDown` fix), and background routes remain unreachable via VoiceOver rotor while modal is open.
- **Evidence to collect:** Pass/fail notes + macOS & Safari version.

## 9. Keyboard-Only End-to-End Walkthrough
- **Action:** Unplug/do not touch mouse/trackpad; complete **Skip to main content** -> type command -> submit -> navigate clarification radio/buttons -> open **Edit** dialog (`Esc` and **Save**) -> approve -> execute -> navigate all 7 routes (`Tab` / `Shift+Tab` / `Enter` / `Space`).
- **Expected outcome:** Visible focus rings everywhere, zero keyboard traps, dialog closes cleanly on `Esc` restoring focus.

## 10. 200% Browser Zoom & Narrow Mobile Reflow (`320px`)
- **Action:** Zoom browser to `200%` at `1280px` width AND test `320px` responsive viewport across Home results, Action cards, History, and Contacts.
- **Expected outcome:** `document.documentElement.scrollWidth <= window.innerWidth` (zero horizontal scrolling), no clipped buttons or truncated primary warnings (`PlanStatusBanner`, `ActionCard`).

## 11. Final Live Hackathon Demonstration Rehearsal
- **Action:** Timed 3-minute end-to-end run: seed/verify synthetic demo contacts -> voice/Wispr command -> AM/PM clarification -> live contextual time shift correction + `v2` re-approval -> execution -> inspect Calendar + `.ics` download + WhatsApp handoff (`Prepared only`, never sent) -> simulate `docker compose stop llm` fallback continuity.
- **Expected outcome:** Rehearsed in `<= 3` minutes cleanly with zero manual DB edits, zero real personal contacts/secrets visible on screen, and zero overclaimed automation.

## 12. Physical Mobile / Desktop PWA Install Verification
- **Action:** Open `http://127.0.0.1:8000/` (or HTTPS tunnel) on desktop Chrome/Edge or Android Chrome, verify `beforeinstallprompt` / **Install app** button availability, install AutoCore as a standalone PWA, launch it, and verify `/api/*` and `.ics` downloads bypass the service worker cache cleanly.
- **Expected outcome:** Standalone window opens with AutoCore icon and offline shell notice when backend is stopped, without caching stale API responses.

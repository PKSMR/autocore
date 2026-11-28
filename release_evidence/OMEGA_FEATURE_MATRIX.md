# Operation Omega — Feature & Verification Matrix

This matrix separates original mandatory P0 features, newly implemented Stage B enhancements, features requiring manual/physical verification, and explicitly deferred/out-of-scope features.

## 1. Original Mandatory Features (P0)

| Feature | Implementation | Automated Verification |
|---|---|---|
| Local-first keyless startup | FastAPI + SQLite WAL (`0001_initial`, `0002_omega_enhancements`) | `pytest` + Docker Compose `up -d` (`200 /ready`) |
| Multilingual command interpretation | `LlamaServerProvider` (`LFM3-1.7B-Q4_K_M`) + `fallback_parser.py` (EN/HI/Hinglish) | `eval110` (`110/110`), `frozen_116` (`115/116`), `pytest` |
| Speech-to-Text (`faster-whisper-small`) | `SpeechService` (`av` incremental decode + bounded executor) | `test_security_speech_and_auth.py`, `eval_omega_suite.py` (`stt_01`/`stt_03`) |
| Wispr Flow-compatible editable composer | Accessible `<textarea>` with optional `wispr_flow` source tag | Vitest + Playwright E2E (physical Wispr Flow pending) |
| Dependency-aware DAG planning & corrections | Kahn topological sort, `plan_version`, `409 STALE_PLAN_VERSION`, `add_action`, `revert_last` | `test_ai_remediation_omega.py`, `test_stage_c_acceptance.py` |
| Ambiguity clarifications | Contact disambiguation, AM/PM meridiem, date, reminder offset, intent confirmation | `zz_meridiemClarification.spec.ts`, `pytest` |
| Policy & explicit approval binding | Allowlist, Pydantic `extra="forbid"`, `(plan_id, plan_version, params_hash)` | `test_concurrency_and_hardening.py`, `test_ics_timezone_and_db.py` |
| Local connectors & truthful drafts | SQLite Calendar + RFC 5545 `.ics`, Tasks, Reminders, Contacts, WhatsApp `wa.me`, Email `mailto:` | `test_stage_c_acceptance.py`, `releaseVerification.spec.ts` |
| Accessible React SPA + fallback harness | React 19 + TS SPA at `/` (`frontend/dist`); `/harness` gated by `expose_diagnostics` | Playwright + Axe WCAG 2.2 AA (`0` violations) |

## 2. Newly Implemented Stage B Enhancements

| Enhancement | Backend & Frontend Modules | Automated Verification |
|---|---|---|
| Complete EN & HI (Devanagari) UI | `frontend/src/i18n/{en,hi,index}.ts`, `AppShell.tsx`, all 7 routes, `<html lang>` | Vitest (`i18nAndPwa.test.tsx`, `stageBRoutesAndPortability.test.tsx`), `omegaStageBAcceptance.spec.ts` |
| Spoken clarification, plan review & TTS echo guard | `useSpeechFeedback.ts`, `VoiceRecorder.tsx`, `ClarificationPanel.tsx` | Vitest (`stageBHomeFeatures.test.tsx`), `useVoiceRecorder` cancel guard |
| Voice-guided approvals (strict approve/execute split) | `router_service.py` (`voice_auth`), `POST /api/v1/assistant/route`, `HomeView.tsx` | `test_stage_b_routing_and_planning.py`, `test_stage_c_acceptance.py` |
| 7-step Guided Mode (`assistedMode`) | `AccessibilityContext.tsx`, `HomeView.tsx` (`>= 44px` targets, Back/Cancel, Repeat) | `stageBHomeFeatures.test.tsx`, `omegaStageBAcceptance.spec.ts` |
| Voice navigation (`navigate`) | `router_service.py` strict 7-route whitelist + quoted-text immunity | `test_stage_b_routing_and_planning.py`, `test_stage_c_acceptance.py` |
| Read-only personal-data retrieval | `services/retrieval.py` (`calendar`, `tasks`, `reminders`, `drafts`, `history`, `recent` scope) | `test_stage_b_data_services.py`, `5c88ea9`, `omegaStageBAcceptance.spec.ts` |
| Daily briefing | `services/briefing.py`, `GET /api/v1/briefing/daily`, `DailyBriefingCard.tsx` | `test_stage_b_api_endpoints.py`, `omegaStageBAcceptance.spec.ts` |
| Calendar conflict detection | `find_calendar_conflicts`, `POST /api/v1/calendar/check-conflicts`, `ActionCard.tsx` | `test_stage_b_routing_and_planning.py`, `omegaStageBAcceptance.spec.ts` |
| Personal context & onboarding guide | `InstallationPreference` (`0002`), `SettingsView.tsx`, `POST /preferences/reset`, `OnboardingGuide.tsx` | `test_stage_b_api_endpoints.py`, `omegaStageBAcceptance.spec.ts` |
| Contact aliases & pronunciation hints | `services/contacts.py`, `ContactsView.tsx` (`allow_duplicate_aliases`, `pronunciation_hint`) | `test_stage_b_data_services.py`, `omegaStageBAcceptance.spec.ts` |
| Command templates + bounded recurrence metadata | `services/templates.py`, `/api/v1/templates*`, `TemplatesPanel.tsx` (fresh plan, never auto-executes) | `test_stage_b_api_endpoints.py`, `omegaStageBAcceptance.spec.ts` |
| Conversational record editing | `task_reopen`, `task_rename`, `calendar_reschedule`, `reminder_reschedule`, `reminder_cancel` | `test_stage_b_api_endpoints.py`, `test_stage_c_acceptance.py` |
| Bounded compensating undo | `services/undo.py`, `GET /api/v1/undo/eligible`, `POST /api/v1/undo`, `UndoConfirmDialog.tsx` | `test_stage_b_data_services.py`, `omegaStageBAcceptance.spec.ts` |
| Installable PWA | `manifest.webmanifest`, `sw.js` (bypasses `/api/*`, `.ics`, mutations), `swRegister.ts`, icons | `i18nAndPwa.test.tsx`, `omegaStageBAcceptance.spec.ts`, Docker `/` & `/manifest.webmanifest` |
| Data portability export/import | `services/portability.py`, `/export/bundle`, `/export/csv/{entity}`, `/import/{preview,apply}` | `test_stage_b_api_endpoints.py`, `omegaStageBAcceptance.spec.ts` |
| Truthful structured explainability | `build_action_explanation()`, `build_plan_explanation()` (EN/HI keys, no raw CoT) | `test_stage_b_routing_and_planning.py` |
| Protected demo cookie auth | `GET/POST /api/v1/auth/session`, `POST /api/v1/auth/logout`, `DemoAuthPrompt.tsx` | `test_security_speech_and_auth.py`, `demoAuth.test.tsx`, `omegaStageBAcceptance.spec.ts` |

## 3. Features Requiring Manual / Physical Verification (Not Performed in Headless Session)
- **Genuine 30-clip human speech evaluation** (`tests/fixtures/human_speech_manifest.json` — 10 each from Pankaj, Daksh, Aryan).
- **Aryan's 50-case blind unseen QA evaluation** (`tests/fixtures/unseen_eval_template.json`).
- **Physical Wispr Flow desktop dictation** (`docs/TEST_PLAN.md`, `docs/HUMAN_QA_CHECKLIST.md`).
- **Physical NVDA (Windows) and VoiceOver (macOS) screen-reader walkthroughs**.
- **Physical mobile/desktop PWA install** (`beforeinstallprompt` / standalone launch).
- **Native ARM64 VM runtime execution** (`docker compose --profile local-llm up --build` on Ampere A1).

## 4. Explicitly Deferred / Out-of-Scope Features (Section 45)
- Live Google Calendar OAuth two-way sync.
- Live Gmail / SMTP email sending.
- Automated WhatsApp message sending (AutoCore only prepares `wa.me` drafts).
- Multi-user SaaS authentication, multi-tenant database isolation, and billing.
- Always-listening background wake-word microphone capture.
- Arbitrary shell execution, arbitrary browser automation, or financial/payment APIs.

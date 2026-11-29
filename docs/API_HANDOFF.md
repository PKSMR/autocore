# AutoCore API Handoff for Frontend Integration (Daksh)

## Base URL & Development Setup
- **Backend Base URL:** `http://127.0.0.1:8000/api/v1`
- **Vite Proxy:** Configured in `frontend/vite.config.ts` (`/api` -> `http://127.0.0.1:8000`)
- **OpenAPI Interactive Docs:** `http://127.0.0.1:8000/docs`
- **Shared TypeScript Types & Client:** `frontend/src/types/autocore.ts` and `frontend/src/api/client.ts`
- **Session / Auth Behavior:** Default standalone local mode is single-user with no login required (`auth_required: false`). When `AUTOCORE_DEMO_ACCESS_TOKEN` is set, `POST /api/v1/auth/session` issues an `HttpOnly; SameSite=Lax` HMAC session cookie (`autocore_demo_session`), and `frontend/src/api/client.ts` sends `credentials: "include"` on all API calls and authenticated `.ics` Blob downloads. Browser `Origin` header is enforced against `AUTOCORE_ALLOWED_ORIGINS`.

## Key Endpoints

| Purpose | Method & Path | Notes |
|---|---|---|
| Health / Readiness | `GET /health`, `GET /ready` | Public minimal probes (`{status: "ok" / "ready"}`) |
| Demo Auth Session | `GET /auth/session`, `POST /auth/session`, `POST /auth/logout` | Cookie session status, token unlock (`401`/`429`), and server-side revocation |
| Capabilities & Model States | `GET /capabilities` | Reports `stt.state`, `llm.state` (`not_installed`, `downloading`, `initializing`, `ready`, `failed`, `disabled`), connectors |
| Speech Transcription | `POST /speech/transcribe` | Accepts `multipart/form-data` (`file`, optional `language_hint`) OR raw audio bytes (`audio/*`, `<= 10 MB`, `<= 60s`) |
| Unified Assistant Router | `POST /assistant/route` | Non-mutating for `voice_auth` and `undo` (ignores client confirmation flags; returns server-issued `confirmation_proposal` bound to active session, plan/version, action hashes & TTL) |
| Server Confirmation Proposals | `POST /confirmations/{proposal_id}/{confirm,cancel,renew}` | Explicit step-2 confirmation, cancellation, or TTL renewal (atomic single-use consumption; session-bound) |
| Interpret / Follow-up Correction | `POST /commands/interpret` | Body: `{text, session_id?, timezone?, input_source, force_new_plan}` |
| List / Get Plans | `GET /plans`, `GET /plans/{plan_id}` | Returns `PlanResponse` with `actions`, `conflicts`, `explanation`, `pending_clarifications`, `spoken_summary` |
| Resolve Clarification | `POST /plans/{plan_id}/clarifications/{clarification_id}/resolve` | Requires `plan_version`, `selected_option_value` or `free_text_value` or `cancel_clarification` |
| Edit / Remove Pending Action | `PATCH /plans/{plan_id}/actions/{action_id}`, `DELETE /plans/{plan_id}/actions/{action_id}?plan_version=N` | Requires `plan_version` |
| Approve / Execute / Retry | `POST /plans/{plan_id}/approve`, `POST /plans/{plan_id}/execute`, `POST /plans/{plan_id}/actions/{action_id}/retry` | Requires `plan_version`; `retry` rejected if `unknown_outcome` or `completed` |
| Daily Briefing | `GET /briefing/daily` | Returns read-only daily summary (events, tasks, due reminders, drafts) with strict IANA timezone validation |
| Command Templates | `GET/POST /templates`, `PATCH/DELETE /templates/{template_id}`, `POST /templates/{template_id}/invoke` | `invoke` creates a fresh reviewable plan; never auto-executes |
| Bounded Undo | `GET /undo/eligible`, `POST /undo/propose`, `POST /undo` | Returns rich candidate metadata (`target_revision`, `target_description`, `target_status`, `target_scheduled_at_utc`, `compensation_operation`, `linked_summary`); explicit disambiguation selection via `/undo/propose` issues a revision/fingerprint/option-locked confirmation proposal; `/undo` enforces atomic SQLite CAS |
| Data Portability | `GET /export/bundle`, `GET /export/csv/{entity_type}`, `POST /import/preview`, `POST /import/apply` | JSON bundle & formula-sanitized CSV exports; streaming `<= 2 MiB` (`413`) preview/apply, strict boolean `replace_existing` (`422`), depth `<= 12`, and stateful single-use `ImportPreviewRecord` binding `(preview_id, preview_hash, replace_existing, db_state_fingerprint, expires_at_utc)` |
| Contacts CRUD + Demo Seed | `GET/POST /contacts`, `PATCH/DELETE /contacts/{id}`, `POST /contacts/seed-demo` | E.164 phone, `aliases`, `pronunciation_hint`, `allow_duplicate_aliases` |
| Calendar, Conflicts & `.ics` | `GET /calendar/events`, `GET /calendar/events/{id}`, `GET /calendar/events/{id}/ics`, `POST /calendar/check-conflicts` | RFC 5545 UTC `.ics` attachment + overlap check |
| Tasks, Reminders, Drafts & History | `GET/PATCH /tasks`, `GET /reminders`, `GET /reminders/due`, `POST /reminders/{id}/acknowledge`, `GET /drafts`, `GET/DELETE /history` | All response datetimes normalized to UTC (`Z`) |
| Preferences | `GET/PATCH /preferences`, `POST /preferences/reset` | `ui_language`, `input_language`, `assisted_mode`, `onboarding_completed`, `default_reminder_offset_minutes`, `default_event_duration_minutes`, `briefing_on_startup`, `timezone`, `tts_enabled`, `text_scale`, `reduced_motion` |

## Important Frontend Rules
1. **Always send `plan.current_version`** on clarification, edit, delete, approve, execute, and retry calls. If HTTP `409` (`STALE_PLAN_VERSION`) is returned, re-fetch `GET /plans/{plan_id}` and prompt the user to review the updated plan.
2. **Never claim a message was sent** for `whatsapp_prepare` or `email_draft`. Render `status_label` (`Prepared — awaiting your action`) and a user-clicked link/button to `result_payload.whatsapp_url` or `result_payload.mailto_url`.
3. **Never auto-open multiple external tabs** on execution; let the user tap/click the action button.
4. **Always keep the text input editable** for Wispr Flow dictation and manual fallback regardless of `stt.state`.

## Error Envelope Format
```json
{
  "error": {
    "code": "STALE_PLAN_VERSION",
    "message": "Human-readable explanation.",
    "details": {},
    "recoverable": true,
    "recovery_hint": "Reload the current plan and review the updated actions."
  }
}
```

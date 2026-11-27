# AutoCore API Handoff for Frontend Integration (Daksh)

## Base URL & Development Setup
- **Backend Base URL:** `http://127.0.0.1:8000/api/v1`
- **Vite Proxy:** Configured in `frontend/vite.config.ts` (`/api` -> `http://127.0.0.1:8000`)
- **OpenAPI Interactive Docs:** `http://127.0.0.1:8000/docs`
- **Shared TypeScript Types & Client:** `frontend/src/types/autocore.ts` and `frontend/src/api/client.ts`
- **Session / Auth Behavior:** Default standalone local mode is single-user with no login required. Browser `Origin` header is enforced against `AUTOCORE_ALLOWED_ORIGINS`.

## Key Endpoints

| Purpose | Method & Path | Notes |
|---|---|---|
| Health / Readiness | `GET /health`, `GET /ready` | Returns `{status: "ok" / "ready"}` |
| Capabilities & Model States | `GET /capabilities` | Reports `stt.state`, `llm.state` (`not_installed`, `downloading`, `initializing`, `ready`, `failed`, `disabled`), connectors |
| Speech Transcription | `POST /speech/transcribe` | Accepts `multipart/form-data` (`file`, optional `language_hint`) OR raw audio bytes (`audio/*`, `<= 10 MB`, `<= 60s`) |
| Interpret / Follow-up Correction | `POST /commands/interpret` | Body: `{text, session_id?, timezone?, input_source, force_new_plan}` |
| List / Get Plans | `GET /plans`, `GET /plans/{plan_id}` | Returns full `PlanResponse` with `actions`, `pending_clarifications`, `spoken_summary` |
| Resolve Clarification | `POST /plans/{plan_id}/clarifications/{clarification_id}/resolve` | Requires `plan_version`, `selected_option_value` or `free_text_value` or `cancel_clarification` |
| Edit Pending Action | `PATCH /plans/{plan_id}/actions/{action_id}` | Requires `plan_version` and updated `params` |
| Remove Pending Action | `DELETE /plans/{plan_id}/actions/{action_id}?plan_version=N` | Cancels one pending action |
| Approve / Reject Plan | `POST /plans/{plan_id}/approve` | Requires `plan_version`, optional `action_ids`, `decision: "approved" \| "rejected"` |
| Execute Approved Actions | `POST /plans/{plan_id}/execute` | Requires `plan_version`, optional `action_ids` |
| Retry Failed Action | `POST /plans/{plan_id}/actions/{action_id}/retry` | Requires `plan_version`; rejected if `unknown_outcome` or `completed` |
| Contacts CRUD + Demo Seed | `GET/POST /contacts`, `PATCH/DELETE /contacts/{id}`, `POST /contacts/seed-demo` | Phone must be valid E.164 (or 10-digit Indian mobile) |
| Calendar & `.ics` Export | `GET /calendar/events`, `GET /calendar/events/{id}`, `GET /calendar/events/{id}/ics` | Returns RFC 5545 `.ics` attachment |
| Tasks | `GET /tasks`, `PATCH /tasks/{id}` | Toggle `status`: `pending` / `completed` |
| Reminders | `GET /reminders`, `GET /reminders/due`, `POST /reminders/{id}/acknowledge` | Poll `/reminders/due` politely (e.g. 30s) when app is open |
| Drafts | `GET /drafts` | Lists prepared WhatsApp & Email drafts (`action_url`) |
| History & Clear | `GET /history`, `DELETE /history` | Local deletion only |
| Preferences | `GET/PATCH /preferences` | Timezone, language, `tts_enabled`, `text_scale`, `reduced_motion`, `demo_mode_enabled` |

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

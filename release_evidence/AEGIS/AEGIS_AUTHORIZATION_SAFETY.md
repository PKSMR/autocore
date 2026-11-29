# Operation Aegis — Transaction Authorization Safety Report

## 1. Fundamental Invariant

> **Speech recognition and natural-language routing propose intent; explicit server-bound confirmation authorizes side effects.**

Operation Aegis enforces strict separation between **understanding an instruction** (`POST /api/v1/assistant/route`) and **committing an authorization or side effect** (`POST /api/v1/confirmations/{proposal_id}/confirm` or explicit UI action endpoints).

---

## 2. Fail-Closed Voice Confirmation Grammar (`backend/app/intelligence/router_service.py`)

Only exact, unambiguous full-string EN/HI/Hinglish utterances classify into an actionable `voice_auth` decision:
- **Approved operations (`approve_all`, `approve_action`, `execute_plan`, `reject_action`, `cancel_plan`):** Full-utterance anchors (`^...$`) with strict single-intent scope.
- **Non-mutating playback/deferral (`read_again`, `defer_execute`):** Allowed without proposal creation (`confirmation_proposal=None`, `is_read_only=True`).
- **Explicit Fail-Closed Rejections (verified via `test_aegis_authz_adversarial.py` & `aegis-reviewer` Vector 1):**
  - Direct EN/HI/Hinglish negations (`"approve mat karo"`, `"do not approve"`, `"haan par abhi mat karo"`, `"don't cancel the plan"`) -> `decision="rejected"` or `403 POLICY_REJECTED` (zero proposal, zero mutation).
  - Questions (`"should I approve all?"`, `"no wait approve?"`) -> `question_or_explanation`, rejected.
  - Conditionals / hypotheticals (`"if okay approve all"`) -> `hypothetical`, rejected.
  - Mixed / compound instructions (`"approve all and execute"`, `"approve all but cancel reminder"`, `"approve all and schedule dentist"`) -> rejected (`approve_execute_combined`, `mixed_contradictory`, `unrecognized_or_trailing_clause`).
  - Reported speech (`"he said approve all"`, `"maine kal bola tha approve all"`) -> `reported_speech`, rejected.
  - Bare / generic affirmations (`"yes"`, `"ok"`, `"haan"`, `"theek hai"`, `"kar do"`, `"हाँ"`, `"ठीक है"`) -> `generic_affirmation`, rejected regardless of client flags.
  - Quoted command payloads (`'Message Aman "approve all"'`) -> routed as `plan_or_correction`, never as voice auth.
  - Oversized confirmation utterances (`> 120` chars) -> `too_long`, rejected.

---

## 3. Non-Mutating `/api/v1/assistant/route` & Client Bypass Immunity (`backend/app/api/v1/router.py`, `backend/app/schemas/api.py`)

- `AssistantRouteRequest` rejects unknown fields via Pydantic `extra="forbid"` (`422` on `"confirmed"`, `"auto_execute"`, `"skip_confirmation"`, `"bypass_policy"`).
- `explicit_confirmation_context` is **ignored for authorization**: supplying `explicit_confirmation_context: true` NEVER skips confirmation, NEVER elevates bare `"yes"`/`"ok"`/`"haan"`, and NEVER mutates any plan or DB record.
- Both `voice_auth` (`approve_all`, `approve_action`, `execute_plan`, `reject_action`, `cancel_plan`) and `undo` return `is_read_only=True` and a server-created `ConfirmationProposalResponse` (`status="pending"`), leaving `plan.status`, `action.status`, approvals, and domain tables completely unchanged until step 2.
- Submitting authorization or undo strings (`"Approve all"`, `"Execute approved actions"`, `"undo last task"`) directly to `POST /api/v1/commands/interpret` returns `403 POLICY_REJECTED`.

---

## 4. Server-Controlled `ConfirmationProposalRecord` Lifecycle (`backend/app/services/confirmations.py`, Migration `0003`)

Every pending proposal stored in `confirmation_proposals` is cryptographically/structurally bound to:
1. **`session_scope`:** `resolve_session_scope(request)` (HMAC demo session fingerprint when protected; `"local_standalone"` in open local mode). Session B cannot confirm/cancel/renew Session A's proposal (`403 POLICY_REJECTED`), and Bearer-only callers cannot hijack another session's cookie-bound proposal (`403`).
2. **`plan_id` & `plan_version`:** Exact optimistic plan version at proposal creation time.
3. **`target_action_ids` & `action_params_hashes_json`:** Exact action IDs and canonical SHA-256 `params_hash` values at proposal time (`409 CONFIRMATION_PARAMS_CHANGED` or `403 CONFIRMATION_TARGET_MISMATCH` on any drift or client ID tampering).
4. **`target_record_id` & `target_updated_at` (for undo):** Prevents stale/cross-target undo after an intervening edit (`409 CONFIRMATION_TARGET_CHANGED` / `INTERVENING_EDIT`).
5. **`expires_at_utc` (`AUTOCORE_CONFIRMATION_TTL_SECONDS`, default `300s`):** Expired proposals fail closed (`409 CONFIRMATION_EXPIRED`); explicit user click on `/renew` extends pending TTL (disallowed on cancelled/consumed/invalidated proposals: `409 CONFIRMATION_NOT_RENEWABLE`).
6. **Atomic One-Time Consumption:** `consume_confirmation_proposal_atomic` performs a conditional SQLite `UPDATE ... WHERE id = :id AND status = 'pending'` checking `rowcount == 1`. Concurrent double-confirm races yield strictly `[200, 409]` with single execution.
7. **Automatic Invalidation:** Editing action parameters (`PATCH /actions`), resolving/cancelling clarifications, adding/correcting via `/commands/interpret`, or executing `/plans/{id}/execute` calls `invalidate_proposals_for_plan`, immediately marking all pending proposals for that plan `"invalidated"`.

---

## 5. Frontend 2-Step Confirmation UI (`frontend/src/`)

- Typing or speaking a confirmation transcript into `ApprovalPanel.tsx` and clicking **Submit voice decision** opens the server-bound **Confirm pending voice decision** card showing bound plan ID/version and expiry timestamp — **never auto-approving or auto-executing**.
- User must explicitly click **Confirm decision**, **Renew timer**, or **Cancel proposal**.
- `Sign out` and session lock immediately clear `voiceAuthState`, pending proposals, active plan state, and `voiceConfirmTranscript` (`HomeView.tsx`, `usePlanWorkflow.ts`, `aegisSafety.test.tsx`).

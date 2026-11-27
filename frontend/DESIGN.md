<!-- Adapted for AutoCore from the user-provided Capy.ai design guide (MIT licensed; original attribution: https://opendesignmd.com/licenses/). This document defines the proposed AutoCore frontend, not an audit of the existing implementation. -->

# AutoCore — Frontend Design System

> Your voice. Your control.

**Design reference:** https://capy.ai/  
**Product:** Accessible, voice-first action orchestration  
**Stack:** React, TypeScript, Vite  
**Audience:** People of all ages and digital skill levels, especially older adults and people with disabilities  
**Accessibility target:** WCAG 2.2 AA  
**Scope:** Functional application UI, not a marketing website

## 1. Overview

AutoCore turns natural spoken or typed instructions into a reviewable plan of real actions. It is not a chatbot, analytics dashboard, or autonomous assistant that silently performs tasks. The interface should make a complex multi-action instruction feel as straightforward as speaking to another person.

Adapt Capy's hard-edged visual language: black navigation rail, generous white canvas, tall condensed display typography, thin black rules, rectangular surfaces and a single teal brand accent. Preserve the strong editorial rhythm and precise alignment. Replace the marketing hero, pricing cards, mascot and promotional content with a usable voice workspace and action review system.

The personality is confident, calm, precise and approachable. Visual character must never come at the cost of comprehension. A first-time user should understand what to do, what AutoCore understood, what is about to happen and what actually happened, without needing technical knowledge.

### Design principles

- **Voice first, not voice only:** microphone, typing and Wispr Flow dictation are valid paths through the same workflow.
- **One clear next action:** the primary control changes with the current workflow stage.
- **Review before execution:** the user sees the plan, corrects it, approves it and explicitly executes it.
- **Make dependencies visible:** changing an appointment time should clearly communicate changes to related reminders and message drafts.
- **Truth over polish:** use actual backend states and results. Never claim a draft was sent or a failed action succeeded.
- **Accessible by default:** larger text, generous targets, visible focus and plain language are part of the base design, not optional extras.
- **Keep it lightweight:** no paid UI dependencies, remote AI APIs, elaborate visual effects or unnecessary assets.

## 2. Visual language

Use stark black and white surfaces, a restrained teal accent, fine outlines and bold typography. The interface should feel like an opinionated, carefully designed tool rather than a generic SaaS template.

- White is the dominant workspace; black anchors navigation and the brand.
- Cards are editorial boxes, not floating soft panels. Use 1px borders, small corner radii and minimal shadow.
- Teal identifies the primary action, selection and active interaction. Do not spread it across decorative elements.
- A thin utility strip may communicate actual application availability, without turning into a promotional banner.
- The microphone is the visual centerpiece on the home screen, not an animated orb or a chat input hidden at the bottom.
- Use a consistent outline icon set (Lucide or an equivalent openly licensed set). Pair meaningful icons with text.
- A simple original AutoCore wordmark is enough for the initial build. No Capy logo, mascot, proprietary graphics or copied screenshots.

## 3. Colors

Use semantic CSS custom properties instead of hardcoded per-component colors. Light mode is the default. Dark mode is P1; the P0 light experience must be complete first.

| Token | Hex | Role |
| --- | --- | --- |
| `--action` | `#63C8C1` | Primary button fill, selected accents, microphone |
| `--action-strong` | `#267B7A` | Dark teal emphasis, focus outlines on light surfaces |
| `--action-soft` | `#ABE4DE` | Subtle active surfaces |
| `--chip` | `#D5F2EF` | Lightweight informational highlights |
| `--ink` | `#000000` | Primary text, strong borders |
| `--ink-soft` | `#3D3D3D` | Secondary text |
| `--muted-ink` | `#6B6B6B` | Supporting labels, never essential instructions alone |
| `--canvas` | `#FFFFFF` | Main workspace, default card |
| `--surface` | `#FAFAFA` | Subtle alternate surface |
| `--surface-quiet` | `#F5F5F5` | Secondary panels and hover backgrounds |
| `--surface-dark` | `#181818` | Dark panels, optional dark theme base |
| `--rail` | `#000000` | Navigation rail |
| `--border` | `#DEDEDE` | Decorative dividers |
| `--border-strong` | `#000000` | Card frames and critical controls |
| `--control-border` | `#767676` | Visible input boundaries on light backgrounds |

### Functional status colors

Teal is the only persistent **brand accent**. Additional colors are permitted only for meaningful semantic feedback, not decoration.

| State | Text / icon | Background |
| --- | --- | --- |
| Success | `#166534` | `#F0FDF4` |
| Warning / needs attention | `#92400E` | `#FFFBEB` |
| Error / destructive | `#B91C1C` | `#FEF2F2` |
| Neutral / pending | `#3D3D3D` | `#F5F5F5` |

Use black text on the light teal primary button; white text on `#63C8C1` is not sufficiently contrasting. Use strong teal for focus on white and light teal for focus on black. Do not use faint gray for actionable borders or rely on color alone to differentiate status. Verify contrast for all actual color combinations and interactive states.

For dark mode, remap semantic tokens to dark surfaces and light text rather than mechanically inverting every color. Keep action text black on the light teal fill. Re-test status colors, focus rings and borders against dark surfaces.

## 4. Typography

Capy's condensed headline is the brand signature, but its monospaced body and micro typography are not suitable as the default for an accessibility-first application. Preserve the display/mono contrast selectively.

Proposed font families: **Bebas Neue** for short Latin display headlines, **Inter** for interface text, **IBM Plex Mono** for compact optional metadata, and **Noto Sans Devanagari** for Hindi script. Use openly licensed distributions and retain their license notices; do not reuse the reference's unverified proprietary fonts. Prefer locally bundled WOFF2 files with system fallbacks; the interface must render without a third-party font request.

| Token | Family | Size | Weight | Line height | Usage |
| --- | --- | --- | --- | --- | --- |
| `hero-display` | Bebas Neue | clamp(2.75rem, 5vw, 4.75rem) | 400 | 1.0 | Short home headline |
| `section-display` | Bebas Neue | 2rem–2.5rem | 400 | 1.1 | Short page headings |
| `heading` | Inter / Noto Sans Devanagari | 1.5rem | 600 | 1.3 | Plan / section titles |
| `card-title` | Inter / Noto Sans Devanagari | 1.125rem–1.25rem | 600 | 1.4 | Action titles |
| `body` | Inter / Noto Sans Devanagari | 1.125rem | 400 | 1.6 | Instructions, plan details, transcript |
| `button` | Inter / Noto Sans Devanagari | 1rem–1.125rem | 600 | 1.4 | Interactive controls |
| `supporting` | Inter / Noto Sans Devanagari | 1rem | 400 | 1.5 | Descriptions and helper text |
| `meta` | IBM Plex Mono / monospace | 0.875rem | 400–500 | 1.5 | Nonessential timestamps and version information |

Use sentence case for controls and long text. Uppercase display type is limited to short brand headings. Never uppercase transcripts or message drafts. Preserve Hindi, English and Hinglish exactly as entered or returned by the backend; do not silently translate. Set language attributes where the language is known. Use Devanagari-capable fallbacks even for display headings. Do not use mono type for long instructions, transcripts or accessibility-critical information.

## 5. Spacing, shape and layout tokens

Use a 4px base rhythm; 2px adjustments are reserved for fine optical alignment.

| Role | Value |
| --- | --- |
| Spacing scale | 4, 8, 12, 16, 20, 24, 32, 40, 48, 64, 80px |
| Small radius | 4px |
| Standard radius | 6px |
| Card radius | 8px maximum |
| Standard border | 1px |
| Focus outline | 3px with 2px offset |
| Standard interactive target | 48px minimum height and width where practical |
| Primary microphone | 104–128px square / circle |
| Desktop navigation rail | 216–240px |
| Main content max width | 1120px |
| Focused voice/plan content | 720–880px |
| Desktop workspace padding | 32–48px |
| Mobile workspace padding | 16–20px |
| Card padding | 16–24px |

A circular microphone button is a deliberate exception to the square-leaning shape system: it communicates a familiar recording interaction. Avoid turning other controls into pills by default. Small status tags can use compact rounded rectangles.

## 6. Application shell and navigation

### Desktop

A persistent black rail on the left and white main workspace on the right. The rail has an original AutoCore wordmark, clear icon-and-text navigation, a prominent Home / new-command entry, and an Accessibility & settings entry near the bottom. A subtle brand-derived line pattern is optional and must not reduce navigation contrast. No newsletter form or pricing links.

Navigation: Home, History, Contacts, Calendar, Tasks, Reminders. Settings can open a dedicated accessible panel or page. Current page uses a clear background/outline treatment, a textual label and `aria-current`.

The main workspace has a compact utility header for page title and capability information. Keep system status understandable (e.g. “Voice recognition unavailable — you can still type”). Developer-level model names, hashes and API health details belong in optional details, not the primary interaction.

### Mobile and narrow screens

Collapse the rail into a compact header with a labeled menu and accessible navigation drawer. Keep Home/new command easy to reach. Stack all content in a single column. Use a normal document flow and avoid a permanently fixed action bar that obscures content or focus. If a sticky control is used, reserve its space and account for safe-area insets and the on-screen keyboard.

Suggested breakpoints: below 768px compact single-column layout; 768–1023px reduced shell; at 1024px and above persistent desktop rail. Breakpoints are guidelines, not device assumptions. Support 320 CSS px wide reflow and 200% text zoom without losing controls or forcing horizontal scrolling for ordinary content.

## 7. Home — voice-first command workspace

The home screen is the product, not a marketing hero. Show one short headline (proposed copy: “YOUR VOICE. YOUR CONTROL.”), a sentence describing the task, the main recording control and a prominent editable input. Keep the main action visible without unnecessary scrolling on typical desktop and mobile screens.

```text
┌───────────────┬──────────────────────────────────────────────┐
│ AUTOCORE      │ Home                     System availability│
│               │                                              │
│ Home          │ YOUR VOICE. YOUR CONTROL.                    │
│ History       │ Tell AutoCore what you want to do.            │
│ Contacts      │                                              │
│ Calendar      │               [ MICROPHONE ]                 │
│ Tasks         │               Start speaking                 │
│ Reminders     │                                              │
│               │ Your instruction                             │
│               │ ┌──────────────────────────────────────────┐ │
│               │ │ Speak, type or dictate with Wispr Flow.  │ │
│               │ └──────────────────────────────────────────┘ │
│               │                   [ Review my plan ]         │
│ Accessibility │ Example instructions                         │
└───────────────┴──────────────────────────────────────────────┘
```

- The microphone has a persistent text label and a separate accessible name. The recording state has a timer and a conspicuous Stop recording control; never rely on a pulsating icon alone.
- Request microphone permission only when the user chooses recording. Keep text input available if permission is denied or speech recognition is unavailable.
- Use a native, multiline textarea for typing, editable transcripts and Wispr Flow dictation. Do not replace it with a simulated editor, intercept system dictation, or submit when dictation merely finishes.
- Label the field “Your instruction” and keep the label visible even when filled. The submitted content must be the user's latest edited text.
- The main text submission button says “Review my plan”, not “Run” or “Send”. Enter inserts a newline in the textarea. Optional shortcuts must not interfere with dictation or assistive technologies.
- Provide two or three optional example instructions using fictional contacts. Selecting an example populates the editor for review; it never executes an action.
- Do not show a giant empty chat history, AI avatar, typing bubble or fake streaming response. Present a structured workflow instead.

## 8. Workflow and interaction states

```text
Voice / typing / Wispr Flow
  → Editable instruction
  → Interpretation
  → Review plan ↔ Clarify / correct / remove actions
  → Explicit approval
  → Separate execution
  → Actual results / user follow-up
```

Keep the same workspace throughout the lifecycle; replace or expand the relevant region instead of navigating through unrelated pages. Maintain a clear heading and a logical focus order for each stage.

| Stage | Visible feedback | Available next actions |
| --- | --- | --- |
| Ready | Recording control and text field | Record, type, dictate, review |
| Recording | “Listening”, elapsed time, stop control | Stop or cancel recording |
| Transcribing | “Transcribing your recording…” | Wait; prevent duplicate submissions |
| Transcript ready | Editable text | Correct or review |
| Interpreting | “Understanding your instruction…” | Wait; retain submitted text |
| Clarification required | Specific question and available choices | Answer with text or voice; use real supported choices |
| Plan ready | Actions, details and dependencies | Edit, remove, approve or reject where supported |
| Approved | Explicit approval confirmation | Execute approved plan; make further corrections |
| Executing | “Carrying out your approved actions…” | Prevent duplicate execution |
| Results | Per-action outcome and follow-up controls | Open prepared draft, export, retry only if permitted, or start new command |
| Stale plan | “This plan changed. Review it again before continuing.” | Refresh plan and review current version |
| Unsupported / cancelled | Plain-language outcome | Revise or start new command |

These are frontend presentation states, not an invented backend enum. Derive them from the actual API response, request lifecycle and existing TypeScript contracts. Never turn a frontend spinner timeout into a claim that backend execution failed.

## 9. Review plan — action cards and dependencies

The plan is the core of AutoCore. Make it the dominant section when interpretation succeeds. Use a vertical stack of readable bordered action cards, not a dense data grid or chat messages.

Each action card shows a type icon and plain-language title, key parameters (date, time, recipient, reminder offset or message text), status, dependency context where applicable, and only those edit/approval/rejection/removal controls the API permits. Display the actual resolved date and time with an understandable timezone where relevant. Display literal draft content in a readable block without truncating essential information.

Use a small version indicator for debugging/transparency if helpful, but make “Plan updated” and the changed fields more prominent than the version number. Example of dependency-aware review:

```text
REVIEW YOUR PLAN                      3 actions · Version 2
Plan updated. Review the changes before approving.

01  Doctor appointment                    Needs approval
    Tomorrow, 11:00 AM                   [Edit] [Remove]
    Changed from 10:00 AM
    │
    ├─ 02  Appointment reminder          Needs approval
    │      Tomorrow, 10:00 AM             [Edit] [Remove]
    │      1 hour before appointment · Changed from 9:00 AM
    │
    └─ 03  WhatsApp draft to Aman         Needs approval
           Doctor appointment at 11 AM   [Edit] [Remove]
           Updated to match appointment

[Approve all eligible actions]              [Reject / cancel*]
[Execute approved actions] — available only when permitted
*Use the exact operations supported by the existing API.
```

This is illustrative demo content, not hardcoded runtime data. Indicate dependencies with an icon/connector and text such as “Linked to doctor appointment”. Do not require a visual graph to understand the relationship. On small screens, use textual dependency labels rather than horizontal connectors.

### Corrections

Provide an obvious “Make a correction” control with a voice/text input in the review workspace. The example “10 nahi, 11 baje” should update the appointment and linked actions based on the backend response. Highlight actual differences with “Changed from…” text, optional struck-through previous values and new values; do not imply a change by color alone. Only compare versions of the same plan when previous data is known. Never calculate or invent linked changes in the UI. Preserve unaffected approvals only if the backend confirms them.

### Clarifications

Place unresolved questions above the approval controls. Use plain-language questions, real backend-supported options and a text response when supported. For contact ambiguity, show differentiating contact information where available. For a time ambiguity, present the actual options. Do not silently select a default recipient, AM/PM, date or reminder offset. Explain why approval is blocked. Restore the plan view after the clarification is resolved.

## 10. Approval and execution

Approval and execution are distinct controls, even if they sit within the same review panel. Approval never triggers execution automatically. The primary button progresses from “Approve…” to “Execute approved actions” only once backend-confirmed eligibility permits execution.

- Support individual and grouped approvals according to the existing contract; do not invent selection semantics the backend cannot honor.
- Show which actions are approved, rejected, pending or blocked, using actual returned state.
- Do not enable execution when the backend disallows it, including unresolved clarifications or stale approval/version state.
- Every plan mutation must use the current version as specified in the API handoff. On `409 STALE_PLAN_VERSION`, fetch the latest plan, show the conflict and require the necessary review/approval again. Never silently replay a stale execution request.
- Prevent duplicate approval/execution clicks while requests are pending. A network failure during execution can leave the outcome uncertain; fetch current state when possible and do not blindly retry.
- Use clear destructive-action confirmation when needed (e.g. contact deletion or plan removal) and ensure keyboard focus returns to a logical place. Avoid redundant confirmation dialogs for ordinary actions already covered by the review/approval workflow.

## 11. Execution results

Display a concise summary based on actual returned outcomes, followed by per-action result cards. Include partial success, failure, skipped/blocked states or uncertain outcomes only when returned or supported by the contract. Never report a plan as fully completed if it still needs user action.

For `whatsapp_prepare` and `email_draft`, display the backend's `status_label` (e.g. “Prepared — awaiting your action”), the prepared content and an explicit “Open WhatsApp” or “Open email draft” link from the returned result payload. The user must choose to open and send it. Do not claim delivery, open links automatically, or mark them sent because a link was opened. Use trusted supported link schemes and accessible labels.

Calendar events and reminders are local unless the backend explicitly indicates otherwise. Provide `.ics` download when supported; do not imply external calendar synchronization. For `unknown_outcome`, explain that completion could not be confirmed and avoid offering unsafe duplicate execution. Show retry controls only where the contract permits them.

Spoken feedback is a complement to the visible result, not a substitute. Use returned `spoken_feedback` and browser speech synthesis where supported, with a user-controlled preference and an explicit stop control. Do not promise voices for languages not available on the device.

## 12. Supporting views

Reuse the same navigation, typography, card/list primitives and empty/error/loading states. No charts or analytics widgets unless a future requirement calls for them.

| View | Purpose and content |
| --- | --- |
| History | Recent plans or execution records available through the existing contract; show date, instruction summary, actual outcome and details. If no history API exists, do not invent one; agree on scope before implementation. |
| Contacts | Searchable readable list, add/edit/delete, clear field labels, accessible validation. Explicit “Add demo contacts” control using fictional seed data. |
| Calendar | Agenda-first list grouped by date; show real event time and title, with `.ics` export. Calendar grid optional, not required for the initial UX. |
| Tasks | Clear titles and actual task state; update using supported API operations. Avoid a dense Kanban board. |
| Reminders | Due and upcoming reminders, linked context and explicit acknowledgement. Poll according to the handoff (approximately every 30 seconds while the app is open); do not imply closed-app notifications. |
| Accessibility & settings | Text size, speech feedback preference, reduced motion respect, and optional light/dark theme. Expose language preferences only where the application can actually honor them. |

## 13. Reusable components

Suggested frontend primitives and feature components (names are proposed; preserve existing project conventions):

| Component | Specification |
| --- | --- |
| `AppShell` / `Sidebar` | Responsive rail, header and navigation with skip-to-content link |
| `Button` | Primary teal/black text, secondary outlined, quiet text action, destructive variant; 48px targets |
| `TextField` / `TextArea` | Visible label, real native input, visible border, associated help/error text |
| `VoiceRecorder` | Start/stop/cancel, elapsed time, permission and recording status |
| `TranscriptEditor` | Accessible textarea with editable transcription and external dictation support |
| `CapabilityNotice` | Plain-language availability and fallback notice; no false readiness indicator |
| `ActionPlan` / `ActionCard` | Actual action data, version changes, dependencies and supported controls |
| `ClarificationPanel` | Blocking questions and supported answer options |
| `ApprovalPanel` | Explicit approval and separate execution controls |
| `ExecutionResults` | Per-action truth, external draft handoff, supported retry/download |
| `StatusLabel` | Icon plus plain text; semantic status style |
| `Alert` / `EmptyState` / `LoadingState` | Actionable feedback, stable layout, no fake progress |
| `AccessibilityControls` | Text scaling, spoken feedback and supported settings |
| `Dialog` | Labeled, keyboard-accessible, focus managed, dismissible when safe |

All interactive components must implement default, hover, focus-visible, active, disabled and pending states where applicable. Disabled controls need a nearby explanation when the reason is not obvious. Keep icon-only controls limited and give them accessible names and adequate hit targets.

## 14. Accessibility, language and motion

WCAG 2.2 AA is the target, not a claim of conformance before testing.

- At least 4.5:1 text contrast for normal text and 3:1 for qualifying large text and essential non-text UI boundaries. Use 48px targets as the product standard, exceeding the baseline minimum where feasible.
- Use semantic landmarks, one logical page heading, native controls, properly associated labels and meaningful link text. Avoid clickable `div`s and unnecessary ARIA.
- Support full keyboard operation with logical tab order, skip navigation, visible focus and no unintended traps. Manage focus after dialogs and significant workflow transitions without moving it unnecessarily during background polling.
- Announce meaningful asynchronous changes through appropriate live regions. Do not announce every recording timer tick, every poll, or every transcript keystroke.
- Support 200% text scaling and narrow reflow. Offer larger text settings without hiding actions or requiring fine pointer control.
- Provide text equivalents for sound, recording indicators, icons and dependency connectors. No voice-only approval or execution path.
- Render multilingual text in its original script. Avoid using flags as language controls. Do not force a translation or promise a fully localized UI unless implemented and tested.
- Motion is functional: 120–180ms simple transitions at most, a restrained recording indicator and ordinary loading feedback. Respect `prefers-reduced-motion`; no autoplay audio, decorative loops, flashing or parallax.
- Use plain language: “Review your plan”, “Change the time”, “Prepared — awaiting your action”. Keep technical error codes and model details available only as optional diagnostics.

## 15. Loading, empty, error and offline states

Use inline feedback close to the affected control or action. Toasts may supplement it but must not be the only place for important feedback. Preserve typed text and usable controls where possible. Display a retry or recovery path only when appropriate.

| Situation | Required behavior |
| --- | --- |
| Microphone denied / unavailable | Explain and keep typing/Wispr Flow available. |
| STT not installed / initializing / disabled / failed | Use capabilities response; explain that dictation or typing still works. |
| LLM unavailable | Use backend-reported deterministic fallback availability; do not invent a fallback. |
| Recording exceeds limits | Enforce the handoff's 60-second / 10 MB constraints; show what to do next. |
| Network / server failure | Show a readable error and safe retry path; preserve user's input. |
| Stale version | Refresh and display latest plan; do not automatically approve or execute it. |
| Partial failure / unknown execution | Show individual results and avoid blind retries. |
| Empty supporting list | Explain what belongs there and provide a supported next action. |
| Due reminder | Visible accessible reminder and acknowledgement, without stealing focus unexpectedly. |

Use the backend error envelope (`code`, `message`, `details`, `recoverable`, `recovery_hint`) to present relevant recovery information. Do not expose raw stack traces, secrets or unnecessary sensitive information. Avoid simulated network progress or hardcoded successful actions.

## 16. Implementation contract for Antigravity

This file defines the frontend design and UX. The repository's `AGENTS.md`, `docs/API_HANDOFF.md`, `docs/SECURITY.md`, `docs/TEST_PLAN.md`, `frontend/src/types/autocore.ts` and `frontend/src/api/client.ts` define the engineering constraints. Inspect those files before implementing. If the design conflicts with the real API, preserve the contract and report the mismatch rather than fabricating an endpoint or result.

- Preserve the existing API client, types, Vite proxy and security requirements. Extend rather than overwrite without justification.
- Build native React components with TypeScript and a centralized CSS token layer. Prefer lightweight CSS and existing dependencies; add only necessary, openly licensed packages. No new UI framework is mandated.
- Keep API base paths configurable or compatible with the existing proxy; do not hardcode localhost in production UI code. Hosting architecture is outside this design document.
- Fetch capabilities before enabling unavailable features. The text input must function independently of microphone/model availability. Wispr Flow compatibility means a real focused text field that accepts external dictation; do not invent a Wispr Flow API or claim a verified source unless it is known.
- Keep backend-returned plan, action and result data authoritative. Retain session context for corrections using the existing contract. Do not hardcode demo outcomes.
- Respect recording limits, stop microphone tracks after use and clean up browser resources. Do not record automatically or add third-party analytics/telemetry by default.
- Keep current plan versions and approval eligibility synchronized with backend responses.
- Use mock data only in clearly isolated development fixtures or tests, never as production success fallback.

## 17. Build order and acceptance criteria

### P0 — Functional frontend

1. Inspect the frontend scaffold and contracts. Make the Vite/React entry point and build work without removing existing integration files.
2. Implement tokens, typography, shell, responsive navigation and accessible primitives.
3. Build Home, native text/voice input, capabilities and editable transcripts. Wire interpretation.
4. Implement actual review cards, clarifications, corrections, approvals, separate execution and result states. Verify stale version handling.
5. Implement supporting views, reminders polling, speech feedback and accessibility controls using the existing API capabilities.
6. Test responsive layout, keyboard navigation, contrast, error recovery and the production build.

### P1 — Optional polish

Dark mode, carefully restrained micro-interactions, custom original brand pattern, richer calendar presentation and installable PWA support. Do not add these ahead of P0 correctness. Do not cache sensitive results or queue execution offline without a separately reviewed design.

### Definition of done

- `npm run build` succeeds; use the repository's configured lint/test commands where present.
- A user can complete the entire text workflow without a microphone or local model download when deterministic fallback is available.
- A user can dictate via Wispr Flow into the native editor, correct the text and explicitly submit it; test on the actual integration environment.
- The appointment demo (10 AM → 11 AM) displays backend-confirmed changes to the appointment, reminder and WhatsApp draft, with the required approval invalidation.
- Approval alone never executes actions. Duplicate submissions and stale plan requests do not cause unintended execution.
- Draft preparation is never labeled as sending. Actual results, partial failures and unknown outcomes are represented faithfully.
- Main flows are usable at 320, 768, 1024 and 1440 CSS px widths; no ordinary content overflow, clipping or inaccessible actions at 200% text zoom.
- Keyboard-only review, correction, approval, execution and navigation work. Screen-reader labels, focus and status announcements are checked; automate accessibility checks and manually verify critical flows.
- Permission denial, unavailable models, empty lists, failed requests and stale versions show meaningful states.
- No paid frontend service, unlicensed copied asset or unapproved external AI dependency is introduced.

## 18. Preserve / avoid

**Preserve:** Capy-inspired black rail, white canvas, teal action accent, condensed display headings, sharp cards, thin rules, original brand identity and generous whitespace. Keep the voice interaction and the human-controlled action lifecycle at the center.

**Avoid:** chatbot clones, generic analytics dashboards, oversized promotional heroes, pricing sections, glassmorphism, gradients, floating orbs, excessive rounded pills, tiny monospace text, heavy shadows, decorative animation, unlabeled icons, mock success, silent execution and duplicated backend logic.

**Scope note:** The Capy reference covers marketing pages rather than application workflows. The voice workspace, screen layouts, font substitutions, functional status colors, responsive behavior and component specifications above are proposed adaptations for AutoCore. Validate them against the actual repository and user testing; this file does not establish that a feature is implemented, that accessibility conformance has been achieved, or that public deployment is ready.

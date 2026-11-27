# AGENTS.md — Repository Engineering Rules for AutoCore

## 1. Project Purpose
AutoCore is a voice-first, local-first AI orchestration and digital accessibility platform ("Everyday Access for All").
Core rule: **AI proposes actions; deterministic software validates, authorizes, executes, and verifies them.**

## 2. Team Ownership Boundaries
Respect module ownership and coordinate before crossing boundaries:
- **Pankaj (Backend / Architecture / AI / Orchestration / DevOps):** `backend/`, `models/`, `scripts/`, `docker-compose.yml`, `docs/ARCHITECTURE.md`, `docs/API_HANDOFF.md`, `docs/SECURITY.md`, `docs/MODELS.md`.
- **Daksh (Frontend / UX / Accessibility):** `frontend/` (final product UI, WCAG 2.2 AA accessibility, responsive design). Note: `frontend/` may initially contain a minimal backend integration harness clearly separated so Daksh can replace or extend it without backend changes.
- **Aryan (QA / Research / Presentation):** `tests/e2e/`, `tests/fixtures/`, `docs/TEST_PLAN.md`, `docs/DEMO.md`, pitch deck & demo materials.

## 3. Non-Negotiable System Invariants
1. Never bypass `policy/` or `orchestration/` to execute connector side effects.
2. Never trust raw LLM output; validate strictly against Pydantic schemas and action allowlists.
3. Never report prepared drafts (`whatsapp_prepare`, `email_draft`, `calendar_export`) as externally sent/booked.
4. Bind approvals to exact `(plan_id, plan_version, action_params_hash)`. Any edit/correction invalidates affected approvals.
5. Never retain raw microphone audio by default; clean up temp audio immediately after STT.
6. Application must start cleanly via `docker compose up --build` with **zero secret API keys** and remain usable via deterministic fallback even when local STT/LLM models are unavailable.
7. Never commit secrets, real user contacts, `.db` files, or large model binaries.

## 4. Coding & Testing Discipline
- Keep business rules authoritative on the backend (`backend/app/`).
- Run `pytest` after backend changes and keep unit, mocked integration, and live model evaluation tests strictly separated.
- Document actual verified behavior in `docs/PROGRESS.md`; never fabricate benchmark or test results.

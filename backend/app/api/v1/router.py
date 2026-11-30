from __future__ import annotations

from collections.abc import AsyncGenerator
from datetime import datetime, timedelta, timezone
import hmac
import json
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Body, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import desc, select, text
from sqlalchemy.orm import Session
from starlette.formparsers import MultiPartException, MultiPartParser

from app.connectors.local_calendar import find_calendar_conflicts, generate_ics_content
from app.connectors.registry import get_connector_registry
from app.core.config import Settings, get_settings
from app.core.errors import (
    AutoCoreError,
    NotFoundError,
    PolicyRejectionError,
    StalePlanVersionError,
    ValidationDomainError,
)
from app.core.security import (
    DEMO_SESSION_COOKIE_NAME,
    DemoSessionManager,
    is_https_request,
    is_request_authenticated,
    resolve_session_scope,
    sanitize_single_line_text,
)
from app.intelligence.llm_adapter import get_intelligence_service
from app.orchestration.engine import execute_plan, record_plan_approvals, retry_failed_action
from app.persistence.database import get_db, transactional_session
from app.persistence.models import (
    ActionRecord,
    CalendarEvent,
    CommandTemplate,
    CommunicationDraft,
    ConfirmationProposalRecord,
    Contact,
    ConversationSession,
    InstallationPreference,
    Plan,
    ReminderItem,
    TaskItem,
)
from app.planning.engine import apply_corrections_to_plan, create_plan_from_intelligence, patch_action_params
from app.schemas.api import (
    ActionPatchRequest,
    ActionRetryRequest,
    AssistantRouteRequest,
    AssistantRouteResponse,
    AuthSessionCreateRequest,
    AuthSessionResponse,
    CalendarConflictCheckRequest,
    CalendarConflictCheckResponse,
    CalendarConflictItem,
    CalendarEventResponse,
    CapabilitiesResponse,
    ClarificationResolveRequest,
    CommunicationDraftResponse,
    ConfirmationActionResponse,
    ConfirmationConfirmRequest,
    ConfirmationProposalResponse,
    ContactCreateRequest,
    ContactResponse,
    ContactUpdateRequest,
    DailyBriefingResponse,
    ImportApplyResponse,
    ImportPreviewResponse,
    InterpretRequest,
    InterpretResponse,
    PlanApprovalRequest,
    PlanExecuteRequest,
    PlanResponse,
    PreferencesResponse,
    PreferencesUpdateRequest,
    ReminderResponse,
    TaskResponse,
    TaskUpdateRequest,
    TemplateCreateRequest,
    TemplateInvokeRequest,
    TemplateInvokeResponse,
    TemplateResponse,
    TemplateUpdateRequest,
    TranscriptionResponse,
    UndoEligibleTargetResponse,
    UndoExecuteRequest,
    UndoExecuteResponse,
    UndoProposeRequest,
)
from app.schemas.intelligence import IntelligenceOutput, ProposedCorrection
from app.services.briefing import build_daily_briefing
from app.services.confirmations import (
    ConfirmationProposalError,
    _load_target_action_ids,
    cancel_confirmation_proposal,
    consume_confirmation_proposal_atomic,
    create_confirmation_proposal,
    invalidate_proposals_for_plan,
    invalidate_undo_proposals_for_target,
    renew_confirmation_proposal,
)
from app.services.contacts import (
    create_contact,
    delete_contact,
    seed_fictional_demo_contacts,
    to_contact_response,
    update_contact,
)
from app.services.plans import (
    build_active_plan_context,
    build_spoken_summary,
    remove_pending_action,
    resolve_clarification,
    serialize_plan,
)
from app.services.portability import (
    MAX_IMPORT_BYTES,
    apply_import_json,
    export_entities_csv,
    export_user_data_json,
    parse_strict_bool,
    preview_import_json,
)
from app.services.retrieval import query_personal_data
from app.services.templates import (
    _UNSET,
    create_template,
    delete_template,
    get_template,
    list_templates,
    update_template,
)
from app.services.undo import (
    build_undo_proposal_binding,
    execute_compensating_undo,
    list_eligible_undo_targets,
)
from app.speech.engine import SpeechBusyError, SpeechTimeoutError, get_speech_service

router = APIRouter(prefix="/api/v1")


class _UploadTooLargeError(Exception):
    pass


def _app_settings(request: Request) -> Settings:
    return getattr(request.app.state, "custom_settings", None) or get_settings()


def _demo_auth(request: Request) -> DemoSessionManager | None:
    return getattr(request.app.state, "demo_auth", None)


async def _bounded_byte_stream(
    stream: AsyncGenerator[bytes, None],
    max_bytes: int,
) -> AsyncGenerator[bytes, None]:
    total = 0
    async for chunk in stream:
        total += len(chunk)
        if total > max_bytes:
            raise _UploadTooLargeError()
        yield chunk


def _get_or_create_preferences(db: Session) -> InstallationPreference:
    pref = db.get(InstallationPreference, "default")
    if pref is None:
        settings = get_settings()
        pref = InstallationPreference(id="default", timezone=settings.default_timezone)
        db.add(pref)
        db.flush()
    return pref


# --- Demo Auth Session ---


@router.get("/auth/session", response_model=AuthSessionResponse)
def get_auth_session(request: Request) -> AuthSessionResponse:
    settings = _app_settings(request)
    if not settings.demo_access_token:
        return AuthSessionResponse(auth_required=False, authenticated=True, mode="open")
    authenticated = is_request_authenticated(request, settings, _demo_auth(request))
    return AuthSessionResponse(auth_required=True, authenticated=authenticated, mode="demo_protected")


@router.post("/auth/session", response_model=AuthSessionResponse)
def create_auth_session(
    req: AuthSessionCreateRequest,
    request: Request,
    response: Response,
) -> AuthSessionResponse | JSONResponse:
    settings = _app_settings(request)
    if not settings.demo_access_token:
        return AuthSessionResponse(auth_required=False, authenticated=True, mode="open")

    if not hmac.compare_digest(req.token, settings.demo_access_token):
        return JSONResponse(
            status_code=401,
            content={
                "error": {
                    "code": "UNAUTHENTICATED",
                    "message": "Invalid demo access token.",
                    "details": {},
                    "recoverable": True,
                }
            },
        )

    demo_auth = _demo_auth(request) or DemoSessionManager(
        settings.demo_access_token,
        ttl_seconds=settings.demo_session_ttl_seconds,
    )
    cookie_val, _, _ = demo_auth.create_session_cookie()
    response.set_cookie(
        key=DEMO_SESSION_COOKIE_NAME,
        value=cookie_val,
        max_age=settings.demo_session_ttl_seconds,
        path="/",
        httponly=True,
        samesite="lax",
        secure=is_https_request(request, settings),
    )
    return AuthSessionResponse(auth_required=True, authenticated=True, mode="demo_protected")


@router.post("/auth/logout", response_model=AuthSessionResponse)
def logout_auth_session(request: Request, response: Response) -> AuthSessionResponse:
    settings = _app_settings(request)
    demo_auth = _demo_auth(request)
    cookie_val = (request.cookies.get(DEMO_SESSION_COOKIE_NAME) or "").strip()
    if cookie_val and demo_auth is not None:
        demo_auth.revoke_session_cookie(cookie_val)

    response.delete_cookie(
        key=DEMO_SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=is_https_request(request, settings),
    )
    auth_required = bool(settings.demo_access_token)
    return AuthSessionResponse(
        auth_required=auth_required,
        authenticated=not auth_required,
        mode="demo_protected" if auth_required else "open",
    )


# --- Health, Readiness & Capabilities ---


@router.get("/health")
def health() -> dict:
    settings = get_settings()
    return {"status": "ok", "app": settings.app_name, "version": settings.app_version}


@router.get("/ready")
def ready(db: Session = Depends(get_db)) -> dict:
    db.execute(text("SELECT 1"))
    return {"status": "ready", "database": "ok"}


@router.get("/capabilities", response_model=CapabilitiesResponse)
def capabilities(request: Request) -> CapabilitiesResponse:
    settings = _app_settings(request)
    speech = get_speech_service()
    intel = get_intelligence_service()
    registry = get_connector_registry()
    return CapabilitiesResponse(
        app_name=settings.app_name,
        version=settings.app_version,
        mode="standalone",
        default_timezone=settings.default_timezone,
        stt=speech.get_status(),
        llm=intel.get_status(),
        deterministic_fallback_available=True,
        wispr_flow_input_supported=True,
        supported_action_types=registry.list_supported_action_types(),
        connectors=registry.describe_capabilities(settings),
    )


# --- Speech Processing ---


@router.post("/speech/transcribe", response_model=TranscriptionResponse)
async def transcribe_audio(
    request: Request,
    language_hint: str | None = Query(default=None, max_length=16),
) -> TranscriptionResponse | JSONResponse:
    settings = _app_settings(request)
    content_type = (request.headers.get("content-type") or "").lower()
    audio_bytes = b""
    effective_lang = language_hint
    size_err = TranscriptionResponse(
        status="transcription_failed",
        text="",
        message=f"Uploaded audio exceeds {settings.max_audio_bytes // (1024 * 1024)} MB limit.",
    )

    if "multipart/form-data" in content_type:
        max_multipart = settings.max_audio_bytes + 65536
        cl_raw = request.headers.get("content-length")
        if cl_raw and cl_raw.isdigit() and int(cl_raw) > max_multipart:
            return size_err
        form = None
        file_obj = None
        try:
            parser = MultiPartParser(
                request.headers,
                _bounded_byte_stream(request.stream(), max_multipart),
                max_files=1,
                max_fields=settings.stt_max_upload_parts,
                max_part_size=65536,
            )
            form = await parser.parse()
            file_obj = form.get("file")
            if not effective_lang and isinstance(form.get("language_hint"), str):
                effective_lang = str(form.get("language_hint"))
            if file_obj is not None and hasattr(file_obj, "read"):
                audio_bytes = await file_obj.read(settings.max_audio_bytes + 1)
        except _UploadTooLargeError:
            return size_err
        except MultiPartException as exc:
            return TranscriptionResponse(
                status="transcription_failed",
                text="",
                message=f"Invalid multipart audio upload: {str(exc)[:120]}",
            )
        except AssertionError:
            return TranscriptionResponse(
                status="transcription_failed",
                text="",
                message="Multipart upload parser (python-multipart) is not installed; send raw audio bytes or install python-multipart.",
            )
        finally:
            if file_obj is not None and hasattr(file_obj, "close"):
                try:
                    await file_obj.close()
                except Exception:
                    pass
            if form is not None:
                try:
                    await form.close()
                except Exception:
                    pass
    else:
        cl_raw = request.headers.get("content-length")
        if cl_raw and cl_raw.isdigit() and int(cl_raw) > settings.max_audio_bytes:
            return size_err
        buf = bytearray()
        async for chunk in request.stream():
            if len(buf) + len(chunk) > settings.max_audio_bytes:
                return size_err
            buf.extend(chunk)
        audio_bytes = bytes(buf)
        del buf

    if len(audio_bytes) > settings.max_audio_bytes:
        return size_err

    speech = get_speech_service()
    try:
        return await speech.transcribe_bytes_async(
            audio_bytes,
            language_hint=effective_lang,
            settings_override=settings,
        )
    except SpeechBusyError:
        return JSONResponse(
            status_code=503,
            headers={"Retry-After": "2"},
            content={
                "error": {
                    "code": "STT_BUSY",
                    "message": "Speech recognition is busy processing another recording. Please retry in a moment.",
                    "details": {},
                    "recoverable": True,
                }
            },
        )
    except SpeechTimeoutError:
        return JSONResponse(
            status_code=503,
            headers={"Retry-After": "2"},
            content={
                "error": {
                    "code": "STT_TIMEOUT",
                    "message": "Speech recognition timed out. Please try a shorter recording or type your command.",
                    "details": {},
                    "recoverable": True,
                }
            },
        )


# --- Intent Interpretation, Assistant Routing & Contextual Corrections ---


def interpret_and_plan(
    *,
    db: Session,
    request: Request,
    text: str,
    session_id: str | None = None,
    timezone_name: str | None = None,
    input_source: str = "manual_text",
    force_new_plan: bool = False,
) -> InterpretResponse | JSONResponse:
    """Shared 3-phase interpretation and deterministic planning flow."""
    settings = _app_settings(request)
    clean_text = sanitize_single_line_text(text, settings.max_command_chars)
    if not clean_text:
        raise ValidationDomainError("Command text cannot be empty.")

    # Phase 1 (read-only snapshot, no SQLite BEGIN IMMEDIATE write lock held during slow LLM I/O)
    prefs = db.scalars(select(InstallationPreference).limit(1)).first()
    tz_name = timezone_name or (prefs.timezone if prefs else None) or settings.default_timezone
    existing_session = db.get(ConversationSession, session_id) if session_id else None
    snap_plan_id: str | None = None
    snap_plan_version: int | None = None
    active_context: dict | None = None
    if existing_session is not None and not force_new_plan and existing_session.active_plan_id:
        snap_plan = db.get(Plan, existing_session.active_plan_id)
        if snap_plan is not None:
            snap_plan_id = snap_plan.id
            snap_plan_version = snap_plan.current_version
            active_context = build_active_plan_context(snap_plan)

    known_names = [c.name for c in db.scalars(select(Contact)).all()]
    now_utc = datetime.now(timezone.utc)
    db.rollback()

    # Phase 2 (stateless/HTTP LLM or deterministic parsing outside ANY DB write transaction)
    interpret_sem = getattr(request.app.state, "interpret_sem", None)
    if interpret_sem is not None and not interpret_sem.acquire(blocking=False):
        return JSONResponse(
            status_code=503,
            headers={"Retry-After": "2"},
            content={
                "error": {
                    "code": "LLM_BUSY",
                    "message": "Command interpretation is currently busy. Please retry in a moment.",
                    "details": {},
                    "recoverable": True,
                }
            },
        )
    try:
        intel_service = get_intelligence_service()
        intel = intel_service.interpret(
            text=clean_text,
            reference_now_utc=now_utc,
            tz_name=tz_name,
            known_contact_names=known_names,
            active_plan_summary=active_context,
        )
    finally:
        if interpret_sem is not None:
            interpret_sem.release()

    if intel.kind == "unsupported":
        reason_text = intel.unsupported_reason or "This request is not supported by AutoCore."
        is_safety_policy = (
            "safety policy" in (intel.summary or "").lower()
            or "cannot execute" in reason_text.lower()
        )
        raise PolicyRejectionError(
            reason_text,
            details={"reason_kind": "policy" if is_safety_policy else "unmatched"},
        )
    if intel.kind in {"approval", "rejection"}:
        raise ValidationDomainError(
            "Please use the Approve or Reject controls on your plan to confirm or decline actions."
        )
    if intel.kind == "clarification" and not intel.actions:
        raise ValidationDomainError(
            intel.summary or "Please clarify your request with a specific action, date, or contact."
        )

    # Phase 3 (atomic transactional write commit with optimistic version check for corrections)
    with transactional_session(db):
        _get_or_create_preferences(db)
        session = db.get(ConversationSession, session_id) if session_id else None
        if session is None:
            session = ConversationSession(title=clean_text[:80])
            db.add(session)
            db.flush()

        active_plan: Plan | None = None
        if not force_new_plan and snap_plan_id:
            active_plan = db.get(Plan, snap_plan_id)
            if intel.kind == "correction":
                if active_plan is None or active_plan.current_version != snap_plan_version:
                    actual_v = active_plan.current_version if active_plan else 0
                    raise StalePlanVersionError(snap_plan_version or 0, actual_v)

        if intel.kind == "correction" and active_plan is not None:
            updated_plan, changes = apply_corrections_to_plan(
                db=db,
                plan=active_plan,
                source_text=clean_text,
                intel=intel,
                reference_now_utc=now_utc,
            )
            invalidate_proposals_for_plan(db, updated_plan.id)
            serialized = serialize_plan(updated_plan)
            outcome = (
                "plan_cancelled"
                if updated_plan.status == "cancelled"
                else ("clarification_needed" if serialized.pending_clarifications else "plan_updated")
            )
            msg = "; ".join(changes) if changes else "Plan updated."
            return InterpretResponse(
                outcome=outcome,
                message=msg,
                spoken_feedback=build_spoken_summary(updated_plan),
                plan=serialized,
            )

        plan = create_plan_from_intelligence(
            db=db,
            session=session,
            source_text=clean_text,
            tz_name=tz_name,
            intel=intel,
        )
        serialized = serialize_plan(plan)
        outcome = "clarification_needed" if serialized.pending_clarifications else "plan_created"
        return InterpretResponse(
            outcome=outcome,
            message=plan.summary,
            spoken_feedback=serialized.spoken_summary,
            plan=serialized,
        )


@router.post("/commands/interpret", response_model=InterpretResponse)
def interpret_command(
    req: InterpretRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> InterpretResponse | JSONResponse:
    return interpret_and_plan(
        db=db,
        request=request,
        text=req.text,
        session_id=req.session_id,
        timezone_name=req.timezone,
        input_source=req.input_source,
        force_new_plan=req.force_new_plan,
    )


def _validate_timezone_strict(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise ValidationDomainError(f"Invalid timezone: {tz_name!r}.") from exc


def _serialize_confirmation_proposal(prop: ConfirmationProposalRecord) -> ConfirmationProposalResponse:
    return ConfirmationProposalResponse(
        id=prop.id,
        operation_type=prop.operation_type,  # type: ignore[arg-type]
        decision=prop.decision,
        plan_id=prop.plan_id,
        plan_version=prop.plan_version,
        target_action_ids=_load_target_action_ids(prop),
        target_record_id=prop.target_record_id,
        cancel_linked_reminders=prop.cancel_linked_reminders,
        summary_en=prop.summary_en,
        summary_hi=prop.summary_hi,
        status=prop.status,
        created_at_utc=prop.created_at_utc,
        expires_at_utc=prop.expires_at_utc,
        consumed_at_utc=prop.consumed_at_utc,
    )


def _voice_auth_proposal_summaries(decision: str, target_action_type: str | None) -> tuple[str, str]:
    if decision == "approve_all":
        return (
            "Approve all eligible actions in this plan.",
            "इस योजना की सभी योग्य कार्रवाइयों को मंज़ूरी दें।",
        )
    if decision == "cancel_plan":
        return (
            "Cancel this active plan.",
            "इस सक्रिय योजना को रद्द करें।",
        )
    if decision == "execute_plan":
        return (
            "Execute approved actions in this plan.",
            "इस योजना की स्वीकृत कार्रवाइयों को चलाएं।",
        )
    label = (target_action_type or "action").replace("_", " ")
    if decision == "approve_action":
        return (
            f"Approve {label} in this plan.",
            f"इस योजना में {label} को मंज़ूरी दें।",
        )
    return (
        f"Reject {label} in this plan.",
        f"इस योजना में {label} को अस्वीकार करें।",
    )


@router.post("/assistant/route", response_model=AssistantRouteResponse)
def route_assistant_command(
    req: AssistantRouteRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AssistantRouteResponse | JSONResponse:
    settings = _app_settings(request)
    clean_text = sanitize_single_line_text(req.text, settings.max_command_chars)
    if not clean_text:
        raise ValidationDomainError("Command text cannot be empty.")

    prefs = db.scalars(select(InstallationPreference).limit(1)).first()
    tz_name = req.timezone or (prefs.timezone if prefs else None) or settings.default_timezone
    _validate_timezone_strict(tz_name)
    pref_lang = (getattr(prefs, "ui_language", None) or getattr(prefs, "preferred_language", None) or "en")
    if pref_lang == "auto":
        pref_lang = "en"

    snap_plan: Plan | None = None
    if req.active_plan_id and not req.force_new_plan:
        snap_plan = db.get(Plan, req.active_plan_id)
    elif req.session_id and not req.force_new_plan:
        existing_session = db.get(ConversationSession, req.session_id)
        if existing_session is not None and existing_session.active_plan_id:
            snap_plan = db.get(Plan, existing_session.active_plan_id)

    has_active_plan = snap_plan is not None and snap_plan.status not in {"completed", "cancelled"}
    active_plan_id = snap_plan.id if has_active_plan else None
    active_context = build_active_plan_context(snap_plan) if has_active_plan else None
    now_utc = datetime.now(timezone.utc)

    # Never trust client-supplied explicit_confirmation_context as authorization
    intel_service = get_intelligence_service()
    route_res = intel_service.route(
        clean_text,
        has_active_plan=has_active_plan,
        active_plan_id=active_plan_id,
        active_plan_summary=active_context,
        explicit_confirmation_context=False,
        reference_now_utc=now_utc,
        tz_name=tz_name,
    )

    if route_res.route_type == "navigate":
        db.rollback()
        nav_dict = route_res.navigate.model_dump() if route_res.navigate else None
        msg = route_res.spoken_feedback or (f"Opening {nav_dict['target']}." if nav_dict else "Navigating.")
        return AssistantRouteResponse(
            route_type="navigate",
            language_detected=route_res.language_detected,
            is_read_only=True,
            requires_confirmation=False,
            message=msg,
            spoken_feedback=msg,
            navigate=nav_dict,
        )

    if route_res.route_type == "retrieve" and route_res.retrieve is not None:
        ret = query_personal_data(
            db,
            query_type=route_res.retrieve.query_domain,
            date_scope=route_res.retrieve.date_scope,
            search_text=route_res.retrieve.entity_query,
            timezone_name=tz_name,
            reference_now_utc=now_utc,
            status_filter=route_res.retrieve.status_filter,
            channel_filter=route_res.retrieve.channel_filter,
        )
        db.rollback()
        msg = ret["summary_hi"] if route_res.language_detected == "hi" else ret["summary_en"]
        return AssistantRouteResponse(
            route_type="retrieve",
            language_detected=route_res.language_detected,
            is_read_only=True,
            requires_confirmation=False,
            message=msg,
            spoken_feedback=msg,
            retrieval=ret,
        )

    if route_res.route_type == "briefing":
        brief_lang = "hi" if route_res.language_detected == "hi" else ("hi" if pref_lang == "hi" else "en")
        briefing = build_daily_briefing(
            db,
            timezone_name=tz_name,
            language=brief_lang,
            reference_now_utc=now_utc,
        )
        db.rollback()
        return AssistantRouteResponse(
            route_type="briefing",
            language_detected=route_res.language_detected,
            is_read_only=True,
            requires_confirmation=False,
            message=briefing["summary"],
            spoken_feedback=briefing["summary"],
            briefing=briefing,
        )

    if route_res.route_type == "undo" and route_res.undo is not None:
        eligible = list_eligible_undo_targets(
            db,
            target_type=route_res.undo.target_type,
            entity_query=route_res.undo.entity_query,
        )
        undo_payload = route_res.undo.model_dump()
        is_hi = route_res.language_detected == "hi"
        is_generic_last = (
            route_res.undo.target_type == "last_action"
            and not (route_res.undo.entity_query or "").strip()
        )
        proposal_resp: ConfirmationProposalResponse | None = None

        if len(eligible) == 1 or (len(eligible) > 1 and is_generic_last):
            top = eligible[0]
            undo_payload["needs_disambiguation"] = False
            undo_payload["selection_required"] = False
            undo_payload["selection_policy"] = (
                "chronological_last_action" if len(eligible) > 1 else "unambiguous_match"
            )
            session_scope = resolve_session_scope(request, settings, _demo_auth(request))
            db.rollback()
            with transactional_session(db):
                binding, ev = build_undo_proposal_binding(db, top["action_id"])
                if not ev.eligible:
                    raise ConfirmationProposalError(
                        ev.explanation or "Selected undo target is no longer eligible.",
                        code="CONFIRMATION_TARGET_CHANGED",
                    )
                title_lbl = top.get("target_title") or top.get("human_title") or top["target_type"]
                rev_lbl = binding.get("target_revision")
                prop = create_confirmation_proposal(
                    db,
                    session_scope=session_scope,
                    operation_type="undo",
                    decision="undo",
                    target_record_id=top["action_id"],
                    expected_record_revision=binding["state_fingerprint"],
                    target_binding=binding,
                    summary_en=(
                        f"Undo '{title_lbl}' ({top['target_type']} revision {rev_lbl}: "
                        f"{binding.get('operation', 'revert')})."
                    ),
                    summary_hi=(
                        f"'{title_lbl}' ({top['target_type']} संशोधन {rev_lbl}) को वापस लें।"
                    ),
                    ttl_seconds=settings.confirmation_ttl_seconds,
                    now_utc=now_utc,
                )
                proposal_resp = _serialize_confirmation_proposal(prop)
            msg = (
                f"एक योग्य रिकॉर्ड मिला ('{top.get('target_title') or top['target_type']}'). आगे बढ़ने के लिए पुष्टि प्रस्ताव को स्वीकार करें।"
                if is_hi
                else (
                    f"Prepared undo proposal for '{top.get('target_title') or top['target_type']}' "
                    "(latest completed action by chronological policy). Confirm the proposal to apply."
                    if is_generic_last and len(eligible) > 1
                    else f"Prepared undo proposal for '{top.get('target_title') or top['target_type']}'. Confirm the proposal to execute undo."
                )
            )
        elif len(eligible) > 1:
            db.rollback()
            undo_payload["needs_disambiguation"] = True
            undo_payload["selection_required"] = True
            undo_payload["selection_policy"] = "explicit_target_selection_required"
            msg = (
                f"'{route_res.undo.entity_query or route_res.undo.target_type}' से मेल खाने वाले {len(eligible)} योग्य रिकॉर्ड मिले हैं। पहले सही रिकॉर्ड चुनें और फिर पुष्टि करें।"
                if is_hi
                else (
                    f"Found {len(eligible)} matching eligible records for your undo request. "
                    "Select the exact target record before generating a confirmation proposal."
                )
            )
        else:
            db.rollback()
            undo_payload["needs_disambiguation"] = False
            undo_payload["selection_required"] = False
            undo_payload["selection_policy"] = "none"
            msg = (
                "वापस लेने के लिए कोई मेल खाने वाली योग्य कार्रवाई नहीं मिली।"
                if is_hi
                else "No matching recent completed actions are currently eligible for bounded undo."
            )

        return AssistantRouteResponse(
            route_type="undo",
            language_detected=route_res.language_detected,
            is_read_only=True,
            requires_confirmation=bool(proposal_resp is not None),
            message=msg,
            spoken_feedback=msg,
            undo=undo_payload,
            undo_candidates=eligible,
            confirmation_proposal=proposal_resp,
        )

    if route_res.route_type == "voice_auth" and route_res.voice_auth is not None:
        va = route_res.voice_auth
        va_dict = va.model_dump()
        if va.decision == "rejected":
            serialized_ro: PlanResponse | None = None
            if req.active_plan_id:
                bound_plan = db.get(Plan, req.active_plan_id)
                if bound_plan is None:
                    raise NotFoundError("Plan", req.active_plan_id)
                if (
                    req.active_plan_version is not None
                    and bound_plan.current_version != req.active_plan_version
                ):
                    raise StalePlanVersionError(req.active_plan_version, bound_plan.current_version)
                serialized_ro = serialize_plan(bound_plan)
            db.rollback()
            msg = va.rejected_reason or route_res.rejection_reason or "Voice authorization rejected."
            return AssistantRouteResponse(
                route_type="voice_auth",
                language_detected=route_res.language_detected,
                is_read_only=True,
                requires_confirmation=False,
                message=msg,
                spoken_feedback=msg,
                rejection_reason=msg,
                voice_auth=va_dict,
                plan=serialized_ro,
                confirmation_proposal=None,
            )

        if not req.active_plan_id or req.active_plan_version is None:
            raise ValidationDomainError(
                "Voice authorization requires explicit active_plan_id and active_plan_version."
            )
        bound_plan = db.get(Plan, req.active_plan_id)
        if bound_plan is None:
            raise NotFoundError("Plan", req.active_plan_id)
        if bound_plan.current_version != req.active_plan_version:
            raise StalePlanVersionError(req.active_plan_version, bound_plan.current_version)

        serialized_ro = serialize_plan(bound_plan)
        if va.decision in {"read_again", "defer_execute"} or va.needs_disambiguation:
            spoken = (
                serialized_ro.spoken_summary
                if va.decision == "read_again"
                else (va.clarification_question or route_res.spoken_feedback or "Awaiting clarification.")
            )
            db.rollback()
            return AssistantRouteResponse(
                route_type="voice_auth",
                language_detected=route_res.language_detected,
                is_read_only=True,
                requires_confirmation=False,
                message=spoken,
                spoken_feedback=spoken,
                voice_auth=va_dict,
                plan=serialized_ro,
                confirmation_proposal=None,
            )

        # Affirmative voice_auth NEVER mutates directly; issue a server ConfirmationProposalRecord instead.
        if va.decision == "cancel_plan":
            target_ids: list[str] | None = [
                a.id for a in bound_plan.actions if a.status != "cancelled"
            ]
            decision_val = "cancel"
        elif va.decision == "approve_all":
            target_ids = None
            decision_val = "approved"
        elif va.decision == "execute_plan":
            target_ids = None
            decision_val = "execute"
        elif va.decision == "approve_action":
            target_ids = list(va.target_action_ids)
            decision_val = "approved"
        else:
            target_ids = list(va.target_action_ids)
            decision_val = "rejected"

        sum_en, sum_hi = _voice_auth_proposal_summaries(va.decision, va.target_action_type)
        session_scope = resolve_session_scope(request, settings, _demo_auth(request))
        plan_id_bound = bound_plan.id
        plan_ver_bound = bound_plan.current_version
        db.rollback()

        with transactional_session(db):
            prop = create_confirmation_proposal(
                db,
                session_scope=session_scope,
                operation_type=va.decision,
                decision=decision_val,
                plan_id=plan_id_bound,
                plan_version=plan_ver_bound,
                target_action_ids=target_ids,
                summary_en=sum_en,
                summary_hi=sum_hi,
                ttl_seconds=settings.confirmation_ttl_seconds,
                now_utc=now_utc,
            )
            prop_resp = _serialize_confirmation_proposal(prop)

        spoken_prop = route_res.spoken_feedback or sum_en
        return AssistantRouteResponse(
            route_type="voice_auth",
            language_detected=route_res.language_detected,
            is_read_only=True,
            requires_confirmation=True,
            message=spoken_prop,
            spoken_feedback=spoken_prop,
            voice_auth=va_dict,
            plan=serialized_ro,
            confirmation_proposal=prop_resp,
        )

    # Rejection guard for bare affirmations outside explicit confirmation context or missing active plan
    if route_res.rejection_reason:
        db.rollback()
        msg = route_res.rejection_reason
        return AssistantRouteResponse(
            route_type=route_res.route_type,
            language_detected=route_res.language_detected,
            is_read_only=True,
            requires_confirmation=False,
            message=msg,
            spoken_feedback=route_res.spoken_feedback or msg,
            rejection_reason=msg,
        )

    plan_result = interpret_and_plan(
        db=db,
        request=request,
        text=clean_text,
        session_id=req.session_id,
        timezone_name=tz_name,
        input_source=req.input_source,
        force_new_plan=req.force_new_plan,
    )
    if isinstance(plan_result, JSONResponse):
        return plan_result

    return AssistantRouteResponse(
        route_type=route_res.route_type,
        language_detected=route_res.language_detected,
        is_read_only=False,
        requires_confirmation=True,
        message=plan_result.message,
        spoken_feedback=plan_result.spoken_feedback,
        record_edit=route_res.record_edit.model_dump() if route_res.record_edit else None,
        interpret=plan_result,
        plan=plan_result.plan,
    )


# --- Server-Controlled Confirmation Proposals ---


@router.post("/confirmations/{proposal_id}/confirm", response_model=ConfirmationActionResponse)
def confirm_proposal_endpoint(
    proposal_id: str,
    request: Request,
    req: ConfirmationConfirmRequest = Body(default_factory=ConfirmationConfirmRequest),
    db: Session = Depends(get_db),
) -> ConfirmationActionResponse:
    settings = _app_settings(request)
    session_scope = resolve_session_scope(request, settings, _demo_auth(request))
    now_utc = datetime.now(timezone.utc)

    with transactional_session(db):
        consumed = consume_confirmation_proposal_atomic(
            db,
            proposal_id,
            session_scope,
            now_utc=now_utc,
            expected_action_ids=req.action_ids,
            expected_cancel_linked_reminders=req.cancel_linked_reminders,
        )
        op = consumed.operation_type
        bound_action_ids = _load_target_action_ids(consumed)
        plan_id = consumed.plan_id
        plan_version = consumed.plan_version
        target_record_id = consumed.target_record_id
        cancel_linked = bool(consumed.cancel_linked_reminders)

        if op == "undo":
            if not target_record_id:
                raise ValidationDomainError("Undo confirmation proposal is missing target_record_id.")
            binding: dict[str, Any] = {}
            if consumed.target_binding_json:
                try:
                    parsed_b = json.loads(consumed.target_binding_json)
                    if isinstance(parsed_b, dict):
                        binding = parsed_b
                except json.JSONDecodeError:
                    binding = {}
            undo_res = execute_compensating_undo(
                db,
                action_id=target_record_id,
                expected_target_updated_at=binding.get("target_updated_at"),
                expected_target_revision=binding.get("target_revision"),
                expected_state_fingerprint=binding.get("state_fingerprint") or consumed.expected_record_revision,
                cancel_linked_reminders=cancel_linked,
            )
            if undo_res.get("status") == "completed" and undo_res.get("target_id"):
                invalidate_undo_proposals_for_target(db, undo_res["target_id"])
            prop_resp = _serialize_confirmation_proposal(consumed)
            return ConfirmationActionResponse(
                proposal=prop_resp,
                undo_result=UndoExecuteResponse(**undo_res),
                message=undo_res.get("summary") or undo_res.get("explanation") or "Undo processed.",
            )

        if op != "execute_plan":
            if not plan_id or plan_version is None:
                raise ValidationDomainError("Confirmation proposal is missing plan binding.")
            plan_mut = db.get(Plan, plan_id)
            if plan_mut is None:
                raise NotFoundError("Plan", plan_id)
            if op == "cancel_plan":
                if plan_mut.current_version != plan_version:
                    raise StalePlanVersionError(plan_version, plan_mut.current_version)
                cancel_intel = IntelligenceOutput(
                    kind="correction",
                    interpretation_mode="deterministic_fallback",
                    language_detected="en",
                    summary="Cancel the pending plan.",
                    corrections=[ProposedCorrection(operation="cancel_plan", target_hint="all")],
                )
                updated, _ = apply_corrections_to_plan(
                    db=db,
                    plan=plan_mut,
                    source_text="Cancel plan (confirmed)",
                    intel=cancel_intel,
                    reference_now_utc=now_utc,
                )
            elif op == "approve_all":
                updated = record_plan_approvals(
                    db=db,
                    plan=plan_mut,
                    expected_plan_version=plan_version,
                    action_ids=bound_action_ids or None,
                    decision="approved",
                    approved_via="voice_in_context",
                )
            else:
                decision_val = "approved" if op == "approve_action" else "rejected"
                updated = record_plan_approvals(
                    db=db,
                    plan=plan_mut,
                    expected_plan_version=plan_version,
                    action_ids=bound_action_ids,
                    decision=decision_val,
                    approved_via="voice_in_context",
                )
            invalidate_proposals_for_plan(db, updated.id)
            serialized_plan = serialize_plan(updated)
            prop_resp = _serialize_confirmation_proposal(consumed)
            return ConfirmationActionResponse(
                proposal=prop_resp,
                plan=serialized_plan,
                message=serialized_plan.spoken_summary,
            )

    # execute_plan runs 2-phase commits after proposal consumption is durably committed
    if not plan_id or plan_version is None:
        raise ValidationDomainError("Execute confirmation proposal is missing plan binding.")
    plan_exec = db.get(Plan, plan_id)
    if plan_exec is None:
        raise NotFoundError("Plan", plan_id)
    updated_exec = execute_plan(
        db=db,
        plan=plan_exec,
        expected_plan_version=plan_version,
        action_ids=bound_action_ids or None,
    )
    if db.in_transaction():
        db.commit()
    with transactional_session(db):
        invalidate_proposals_for_plan(db, updated_exec.id)
        refreshed_prop = db.get(ConfirmationProposalRecord, proposal_id)
        prop_resp = _serialize_confirmation_proposal(refreshed_prop or consumed)
    serialized_exec = serialize_plan(updated_exec)
    return ConfirmationActionResponse(
        proposal=prop_resp,
        plan=serialized_exec,
        message=serialized_exec.spoken_summary,
    )


@router.post("/confirmations/{proposal_id}/cancel", response_model=ConfirmationProposalResponse)
def cancel_proposal_endpoint(
    proposal_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> ConfirmationProposalResponse:
    settings = _app_settings(request)
    session_scope = resolve_session_scope(request, settings, _demo_auth(request))
    with transactional_session(db):
        cancelled = cancel_confirmation_proposal(db, proposal_id, session_scope)
        return _serialize_confirmation_proposal(cancelled)


@router.post("/confirmations/{proposal_id}/renew", response_model=ConfirmationProposalResponse)
def renew_proposal_endpoint(
    proposal_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> ConfirmationProposalResponse:
    settings = _app_settings(request)
    session_scope = resolve_session_scope(request, settings, _demo_auth(request))
    with transactional_session(db):
        renewed = renew_confirmation_proposal(
            db,
            proposal_id,
            session_scope,
            ttl_seconds=settings.confirmation_ttl_seconds,
        )
        return _serialize_confirmation_proposal(renewed)


# --- Plan Management, Clarifications, Approvals & Execution ---


@router.get("/plans", response_model=list[PlanResponse])
def list_plans(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[PlanResponse]:
    plans = list(
        db.scalars(select(Plan).order_by(desc(Plan.created_at)).offset(offset).limit(limit)).all()
    )
    return [serialize_plan(p) for p in plans]


@router.get("/plans/{plan_id}", response_model=PlanResponse)
def get_plan(plan_id: str, db: Session = Depends(get_db)) -> PlanResponse:
    plan = db.get(Plan, plan_id)
    if plan is None:
        raise NotFoundError("Plan", plan_id)
    return serialize_plan(plan)


@router.post("/plans/{plan_id}/clarifications/{clarification_id}/resolve", response_model=PlanResponse)
def resolve_plan_clarification(
    plan_id: str,
    clarification_id: str,
    req: ClarificationResolveRequest,
    db: Session = Depends(get_db),
) -> PlanResponse:
    with transactional_session(db):
        plan = db.get(Plan, plan_id)
        if plan is None:
            raise NotFoundError("Plan", plan_id)
        updated = resolve_clarification(
            db=db,
            plan=plan,
            clarification_id=clarification_id,
            expected_plan_version=req.plan_version,
            selected_option_value=req.selected_option_value,
            free_text_value=req.free_text_value,
            cancel_clarification=req.cancel_clarification,
        )
        invalidate_proposals_for_plan(db, updated.id)
        return serialize_plan(updated)


@router.patch("/plans/{plan_id}/actions/{action_id}", response_model=PlanResponse)
def edit_plan_action(
    plan_id: str,
    action_id: str,
    req: ActionPatchRequest,
    db: Session = Depends(get_db),
) -> PlanResponse:
    with transactional_session(db):
        plan = db.get(Plan, plan_id)
        if plan is None:
            raise NotFoundError("Plan", plan_id)
        action = next((a for a in plan.actions if a.id == action_id), None)
        if action is None:
            raise NotFoundError("Action", action_id)
        patch_action_params(db, plan, action, req.plan_version, req.params)
        invalidate_proposals_for_plan(db, plan.id)
        return serialize_plan(plan)


@router.delete("/plans/{plan_id}/actions/{action_id}", response_model=PlanResponse)
def delete_plan_action(
    plan_id: str,
    action_id: str,
    plan_version: int = Query(..., ge=1),
    db: Session = Depends(get_db),
) -> PlanResponse:
    with transactional_session(db):
        plan = db.get(Plan, plan_id)
        if plan is None:
            raise NotFoundError("Plan", plan_id)
        updated = remove_pending_action(db, plan, action_id, plan_version)
        invalidate_proposals_for_plan(db, updated.id)
        return serialize_plan(updated)


@router.post("/plans/{plan_id}/approve", response_model=PlanResponse)
def approve_plan(plan_id: str, req: PlanApprovalRequest, db: Session = Depends(get_db)) -> PlanResponse:
    with transactional_session(db):
        plan = db.get(Plan, plan_id)
        if plan is None:
            raise NotFoundError("Plan", plan_id)
        updated = record_plan_approvals(
            db=db,
            plan=plan,
            expected_plan_version=req.plan_version,
            action_ids=req.action_ids,
            decision=req.decision,
            approved_via=req.approved_via,
        )
        invalidate_proposals_for_plan(db, updated.id)
        return serialize_plan(updated)


@router.post("/plans/{plan_id}/execute", response_model=PlanResponse)
def run_plan(plan_id: str, req: PlanExecuteRequest, db: Session = Depends(get_db)) -> PlanResponse:
    plan = db.get(Plan, plan_id)
    if plan is None:
        raise NotFoundError("Plan", plan_id)
    updated = execute_plan(
        db=db,
        plan=plan,
        expected_plan_version=req.plan_version,
        action_ids=req.action_ids,
    )
    if db.in_transaction():
        db.commit()
    with transactional_session(db):
        invalidate_proposals_for_plan(db, updated.id)
    return serialize_plan(updated)


@router.post("/plans/{plan_id}/actions/{action_id}/retry", response_model=PlanResponse)
def retry_action(
    plan_id: str,
    action_id: str,
    req: ActionRetryRequest,
    db: Session = Depends(get_db),
) -> PlanResponse:
    with transactional_session(db):
        plan = db.get(Plan, plan_id)
        if plan is None:
            raise NotFoundError("Plan", plan_id)
        updated = retry_failed_action(db, plan, action_id, req.plan_version)
        invalidate_proposals_for_plan(db, updated.id)
        return serialize_plan(updated)


# --- Contacts ---


@router.get("/contacts", response_model=list[ContactResponse])
def list_contacts(
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[ContactResponse]:
    contacts = list(db.scalars(select(Contact).order_by(Contact.name)).all())
    if q:
        ql = q.strip().lower()
        contacts = [
            c
            for c in contacts
            if ql in c.normalized_name
            or ql in (c.relationship_label or "").lower()
            or ql in (c.aliases_json or "").lower()
        ]
    return [to_contact_response(c) for c in contacts[offset : offset + limit]]


@router.post("/contacts", response_model=ContactResponse, status_code=201)
def create_contact_endpoint(req: ContactCreateRequest, db: Session = Depends(get_db)) -> ContactResponse:
    with transactional_session(db):
        c = create_contact(db, req)
        return to_contact_response(c)


@router.patch("/contacts/{contact_id}", response_model=ContactResponse)
def update_contact_endpoint(
    contact_id: str, req: ContactUpdateRequest, db: Session = Depends(get_db)
) -> ContactResponse:
    with transactional_session(db):
        c = update_contact(db, contact_id, req)
        return to_contact_response(c)


@router.delete("/contacts/{contact_id}", status_code=204)
def delete_contact_endpoint(contact_id: str, db: Session = Depends(get_db)) -> Response:
    with transactional_session(db):
        delete_contact(db, contact_id)
    return Response(status_code=204)


@router.post("/contacts/seed-demo", response_model=list[ContactResponse])
def seed_demo_contacts_endpoint(db: Session = Depends(get_db)) -> list[ContactResponse]:
    with transactional_session(db):
        created = seed_fictional_demo_contacts(db)
        return [to_contact_response(c) for c in created]


# --- Local Calendar, Tasks, Reminders, Drafts ---


@router.get("/calendar/events", response_model=list[CalendarEventResponse])
def list_calendar_events(
    limit: int = Query(default=50, ge=1, le=200),
    include_cancelled: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[CalendarEventResponse]:
    stmt = select(CalendarEvent).order_by(CalendarEvent.start_at_utc)
    if not include_cancelled:
        stmt = stmt.where(CalendarEvent.status != "cancelled")
    events = list(db.scalars(stmt.limit(limit)).all())
    return [
        CalendarEventResponse(
            id=e.id,
            action_id=e.action_id,
            title=e.title,
            start_at_utc=e.start_at_utc,
            end_at_utc=e.end_at_utc,
            timezone=e.timezone,
            location=e.location,
            description=e.description,
            ics_uid=e.ics_uid,
            status=e.status,
            created_at=e.created_at,
        )
        for e in events
    ]


@router.get("/calendar/events/{event_id}", response_model=CalendarEventResponse)
def get_calendar_event(event_id: str, db: Session = Depends(get_db)) -> CalendarEventResponse:
    e = db.get(CalendarEvent, event_id)
    if e is None:
        raise NotFoundError("CalendarEvent", event_id)
    return CalendarEventResponse(
        id=e.id,
        action_id=e.action_id,
        title=e.title,
        start_at_utc=e.start_at_utc,
        end_at_utc=e.end_at_utc,
        timezone=e.timezone,
        location=e.location,
        description=e.description,
        ics_uid=e.ics_uid,
        status=e.status,
        created_at=e.created_at,
    )


@router.post("/calendar/check-conflicts", response_model=CalendarConflictCheckResponse)
def check_calendar_conflicts_endpoint(
    req: CalendarConflictCheckRequest,
    db: Session = Depends(get_db),
) -> CalendarConflictCheckResponse:
    tz = _validate_timezone_strict(req.timezone)
    start_utc = (
        req.start_at_utc.replace(tzinfo=timezone.utc)
        if req.start_at_utc.tzinfo is None
        else req.start_at_utc.astimezone(timezone.utc)
    )
    if req.end_at_utc is not None:
        end_utc = (
            req.end_at_utc.replace(tzinfo=timezone.utc)
            if req.end_at_utc.tzinfo is None
            else req.end_at_utc.astimezone(timezone.utc)
        )
    else:
        prefs = db.scalars(select(InstallationPreference).limit(1)).first()
        dur = req.duration_minutes or (prefs.default_event_duration_minutes if prefs else None) or 60
        end_utc = start_utc + timedelta(minutes=int(dur))

    if end_utc <= start_utc:
        raise ValidationDomainError("end_at_utc must be strictly after start_at_utc.")

    matches = find_calendar_conflicts(
        db,
        start_utc,
        end_utc,
        exclude_event_id=req.exclude_event_id,
    )
    warning: str | None = None
    if matches:
        first = matches[0]
        fs = (first.start_at_utc.replace(tzinfo=timezone.utc) if first.start_at_utc.tzinfo is None else first.start_at_utc).astimezone(tz).strftime("%I:%M %p").lstrip("0")
        fe = (first.end_at_utc.replace(tzinfo=timezone.utc) if first.end_at_utc.tzinfo is None else first.end_at_utc).astimezone(tz).strftime("%I:%M %p").lstrip("0")
        extra = f" (+{len(matches) - 1} more)" if len(matches) > 1 else ""
        warning = (
            f"Overlaps with existing calendar event '{first.title}' ({fs} - {fe}){extra}."
        )
    return CalendarConflictCheckResponse(
        has_conflict=bool(matches),
        conflict_warning=warning,
        conflicts=[
            CalendarConflictItem(
                event_id=ev.id,
                title=ev.title,
                start_at_utc=ev.start_at_utc,
                end_at_utc=ev.end_at_utc,
                timezone=ev.timezone,
                status=ev.status,
            )
            for ev in matches
        ],
    )


@router.get("/calendar/events/{event_id}/ics")
def download_calendar_ics(event_id: str, db: Session = Depends(get_db)) -> Response:
    e = db.get(CalendarEvent, event_id)
    if e is None:
        raise NotFoundError("CalendarEvent", event_id)
    linked_rem = db.scalars(select(ReminderItem).where(ReminderItem.linked_event_id == e.id)).first()
    ics = generate_ics_content(e, reminder_minutes=linked_rem.offset_minutes if linked_rem else None)
    return Response(
        content=ics,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="autocore-{e.id}.ics"'},
    )


@router.get("/tasks", response_model=list[TaskResponse])
def list_tasks(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[TaskResponse]:
    tasks = list(
        db.scalars(select(TaskItem).order_by(desc(TaskItem.created_at)).offset(offset).limit(limit)).all()
    )
    return [
        TaskResponse(
            id=t.id,
            action_id=t.action_id,
            plan_id=t.plan_id,
            title=t.title,
            description=t.description,
            due_at_utc=t.due_at_utc,
            timezone=t.timezone,
            status=t.status,
            completed_at=t.completed_at,
            created_at=t.created_at,
        )
        for t in tasks
    ]


@router.patch("/tasks/{task_id}", response_model=TaskResponse)
def update_task(task_id: str, req: TaskUpdateRequest, db: Session = Depends(get_db)) -> TaskResponse:
    with transactional_session(db):
        t = db.get(TaskItem, task_id)
        if t is None:
            raise NotFoundError("Task", task_id)
        if req.title is not None:
            cleaned_title = sanitize_single_line_text(req.title, 200)
            if not cleaned_title:
                raise ValidationDomainError("Task title cannot be empty.")
            t.title = cleaned_title
        if req.description is not None:
            t.description = req.description[:2000]
        if req.status is not None:
            t.status = req.status
            t.completed_at = datetime.now(timezone.utc) if req.status == "completed" else None
        db.flush()
        invalidate_undo_proposals_for_target(db, t.id)
        return TaskResponse(
            id=t.id,
            action_id=t.action_id,
            plan_id=t.plan_id,
            title=t.title,
            description=t.description,
            due_at_utc=t.due_at_utc,
            timezone=t.timezone,
            status=t.status,
            completed_at=t.completed_at,
            created_at=t.created_at,
        )


@router.get("/reminders", response_model=list[ReminderResponse])
def list_reminders(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[ReminderResponse]:
    rems = list(
        db.scalars(select(ReminderItem).order_by(ReminderItem.remind_at_utc).offset(offset).limit(limit)).all()
    )
    return [
        ReminderResponse(
            id=r.id,
            action_id=r.action_id,
            plan_id=r.plan_id,
            linked_event_id=r.linked_event_id,
            linked_task_id=r.linked_task_id,
            title=r.title,
            remind_at_utc=r.remind_at_utc,
            timezone=r.timezone,
            offset_minutes=r.offset_minutes,
            status=r.status,
            delivered_at=r.delivered_at,
            created_at=r.created_at,
        )
        for r in rems
    ]


@router.get("/reminders/due", response_model=list[ReminderResponse])
def list_due_reminders(db: Session = Depends(get_db)) -> list[ReminderResponse]:
    now = datetime.now(timezone.utc)
    rems = list(
        db.scalars(
            select(ReminderItem).where(
                ReminderItem.status == "scheduled",
                ReminderItem.remind_at_utc <= now,
            )
        ).all()
    )
    return [
        ReminderResponse(
            id=r.id,
            action_id=r.action_id,
            plan_id=r.plan_id,
            linked_event_id=r.linked_event_id,
            linked_task_id=r.linked_task_id,
            title=r.title,
            remind_at_utc=r.remind_at_utc,
            timezone=r.timezone,
            offset_minutes=r.offset_minutes,
            status=r.status,
            delivered_at=r.delivered_at,
            created_at=r.created_at,
        )
        for r in rems
    ]


@router.post("/reminders/{reminder_id}/acknowledge", response_model=ReminderResponse)
def acknowledge_reminder(reminder_id: str, db: Session = Depends(get_db)) -> ReminderResponse:
    with transactional_session(db):
        r = db.get(ReminderItem, reminder_id)
        if r is None:
            raise NotFoundError("Reminder", reminder_id)
        if r.status == "scheduled":
            r.status = "delivered"
            r.delivered_at = datetime.now(timezone.utc)
            db.flush()
            invalidate_undo_proposals_for_target(db, r.id)
        return ReminderResponse(
            id=r.id,
            action_id=r.action_id,
            plan_id=r.plan_id,
            linked_event_id=r.linked_event_id,
            linked_task_id=r.linked_task_id,
            title=r.title,
            remind_at_utc=r.remind_at_utc,
            timezone=r.timezone,
            offset_minutes=r.offset_minutes,
            status=r.status,
            delivered_at=r.delivered_at,
            created_at=r.created_at,
        )


@router.get("/drafts", response_model=list[CommunicationDraftResponse])
def list_drafts(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[CommunicationDraftResponse]:
    drafts = list(
        db.scalars(select(CommunicationDraft).order_by(desc(CommunicationDraft.created_at)).offset(offset).limit(limit)).all()
    )
    return [
        CommunicationDraftResponse(
            id=d.id,
            action_id=d.action_id,
            channel=d.channel,
            contact_id=d.contact_id,
            recipient_name=d.recipient_name,
            recipient_address=d.recipient_address,
            subject=d.subject,
            body=d.body,
            action_url=d.action_url,
            status=d.status,
            created_at=d.created_at,
        )
        for d in drafts
    ]


# --- History & Preferences ---


@router.get("/history", response_model=list[PlanResponse])
def get_history(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[PlanResponse]:
    plans = list(
        db.scalars(select(Plan).order_by(desc(Plan.created_at)).offset(offset).limit(limit)).all()
    )
    return [serialize_plan(p) for p in plans]


@router.delete("/history")
def clear_local_history(db: Session = Depends(get_db)) -> dict:
    from sqlalchemy import delete as sa_delete, update as sa_update

    with transactional_session(db):
        # Clear ORM references and detach domain rows safely before bulk delete so SQLite
        # ON DELETE SET NULL / CASCADE works cleanly without SQLAlchemy SAWarning mismatches.
        db.expire_all()
        plan_count = len(list(db.scalars(select(Plan.id)).all()))
        # Explicitly detach preserved local domain tables from actions/plans first
        db.execute(sa_update(CalendarEvent).values(action_id=None))
        db.execute(sa_update(TaskItem).values(action_id=None, plan_id=None))
        db.execute(sa_update(ReminderItem).values(action_id=None, plan_id=None))
        db.execute(sa_update(CommunicationDraft).values(action_id=None))
        db.execute(sa_delete(Plan))
        db.execute(sa_delete(ConversationSession))
        db.flush()
    return {
        "deleted_plans": plan_count,
        "notice": (
            "Local plan and conversation history deleted. "
            "Deleting local history does not reverse any previously executed external actions."
        ),
    }


def _serialize_preferences(p: InstallationPreference) -> PreferencesResponse:
    return PreferencesResponse(
        timezone=p.timezone,
        preferred_language=p.preferred_language,
        tts_enabled=p.tts_enabled,
        text_scale=p.text_scale,
        reduced_motion=p.reduced_motion,
        demo_mode_enabled=p.demo_mode_enabled,
        ui_language=p.ui_language,
        input_language=p.input_language,
        assisted_mode=p.assisted_mode,
        onboarding_completed=p.onboarding_completed,
        default_reminder_offset_minutes=p.default_reminder_offset_minutes,
        default_event_duration_minutes=p.default_event_duration_minutes,
        briefing_on_startup=p.briefing_on_startup,
    )


@router.get("/preferences", response_model=PreferencesResponse)
def get_preferences(db: Session = Depends(get_db)) -> PreferencesResponse:
    with transactional_session(db):
        p = _get_or_create_preferences(db)
        return _serialize_preferences(p)


@router.patch("/preferences", response_model=PreferencesResponse)
def update_preferences(req: PreferencesUpdateRequest, db: Session = Depends(get_db)) -> PreferencesResponse:
    with transactional_session(db):
        p = _get_or_create_preferences(db)
        if req.timezone is not None:
            _validate_timezone_strict(req.timezone)
            p.timezone = req.timezone
        if req.preferred_language is not None:
            p.preferred_language = req.preferred_language
        if req.tts_enabled is not None:
            p.tts_enabled = req.tts_enabled
        if req.text_scale is not None:
            p.text_scale = req.text_scale
        if req.reduced_motion is not None:
            p.reduced_motion = req.reduced_motion
        if req.demo_mode_enabled is not None:
            p.demo_mode_enabled = req.demo_mode_enabled
        if req.ui_language is not None:
            p.ui_language = req.ui_language
        if req.input_language is not None:
            p.input_language = req.input_language
        if req.assisted_mode is not None:
            p.assisted_mode = req.assisted_mode
        if req.onboarding_completed is not None:
            p.onboarding_completed = req.onboarding_completed
        if "default_reminder_offset_minutes" in req.model_fields_set:
            p.default_reminder_offset_minutes = req.default_reminder_offset_minutes
        if req.default_event_duration_minutes is not None:
            p.default_event_duration_minutes = req.default_event_duration_minutes
        if req.briefing_on_startup is not None:
            p.briefing_on_startup = req.briefing_on_startup
        db.flush()
        return _serialize_preferences(p)


@router.post("/preferences/reset", response_model=PreferencesResponse)
def reset_preferences(request: Request, db: Session = Depends(get_db)) -> PreferencesResponse:
    settings = _app_settings(request)
    with transactional_session(db):
        p = _get_or_create_preferences(db)
        p.timezone = settings.default_timezone
        p.preferred_language = "auto"
        p.tts_enabled = True
        p.text_scale = "normal"
        p.reduced_motion = False
        p.demo_mode_enabled = True
        p.ui_language = "en"
        p.input_language = "auto"
        p.assisted_mode = False
        p.onboarding_completed = False
        p.default_reminder_offset_minutes = None
        p.default_event_duration_minutes = 60
        p.briefing_on_startup = False
        db.flush()
        return _serialize_preferences(p)


# --- Daily Briefing ---


@router.get("/briefing/daily", response_model=DailyBriefingResponse)
def get_daily_briefing(
    request: Request,
    timezone_name: str | None = Query(default=None, alias="timezone", max_length=64),
    language: str | None = Query(default=None, max_length=16),
    db: Session = Depends(get_db),
) -> DailyBriefingResponse:
    settings = _app_settings(request)
    prefs = db.scalars(select(InstallationPreference).limit(1)).first()
    tz_val = timezone_name or (prefs.timezone if prefs else None) or settings.default_timezone
    _validate_timezone_strict(tz_val)
    lang_val = language or (prefs.ui_language if prefs else None) or "en"
    briefing = build_daily_briefing(db, timezone_name=tz_val, language=lang_val)
    return DailyBriefingResponse(**briefing)


# --- Command Templates ---


def _serialize_template(tpl: CommandTemplate) -> TemplateResponse:
    return TemplateResponse(
        id=tpl.id,
        name=tpl.name,
        description=tpl.description,
        command_text=tpl.command_text,
        preferred_language=tpl.preferred_language,
        recurrence_rule=tpl.recurrence_rule,
        recurrence_interval=tpl.recurrence_interval,
        recurrence_count=tpl.recurrence_count,
        created_at=tpl.created_at,
        updated_at=tpl.updated_at,
    )


@router.get("/templates", response_model=list[TemplateResponse])
def list_templates_endpoint(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[TemplateResponse]:
    return [_serialize_template(t) for t in list_templates(db, limit=limit, offset=offset)]


@router.post("/templates", response_model=TemplateResponse, status_code=201)
def create_template_endpoint(req: TemplateCreateRequest, db: Session = Depends(get_db)) -> TemplateResponse:
    with transactional_session(db):
        tpl = create_template(
            db,
            name=req.name,
            command_text=req.command_text,
            description=req.description,
            preferred_language=req.preferred_language,
            recurrence_rule=req.recurrence_rule,
            recurrence_interval=req.recurrence_interval,
            recurrence_count=req.recurrence_count,
        )
        return _serialize_template(tpl)


@router.patch("/templates/{template_id}", response_model=TemplateResponse)
def update_template_endpoint(
    template_id: str,
    req: TemplateUpdateRequest,
    db: Session = Depends(get_db),
) -> TemplateResponse:
    fields = req.model_fields_set
    with transactional_session(db):
        tpl = update_template(
            db,
            template_id,
            name=req.name if "name" in fields else _UNSET,
            description=req.description if "description" in fields else _UNSET,
            command_text=req.command_text if "command_text" in fields else _UNSET,
            preferred_language=req.preferred_language if "preferred_language" in fields else _UNSET,
            recurrence_rule=req.recurrence_rule if "recurrence_rule" in fields else _UNSET,
            recurrence_interval=req.recurrence_interval if "recurrence_interval" in fields else _UNSET,
            recurrence_count=req.recurrence_count if "recurrence_count" in fields else _UNSET,
        )
        return _serialize_template(tpl)


@router.delete("/templates/{template_id}", status_code=204)
def delete_template_endpoint(template_id: str, db: Session = Depends(get_db)) -> Response:
    with transactional_session(db):
        delete_template(db, template_id)
    return Response(status_code=204)


@router.post("/templates/{template_id}/invoke", response_model=TemplateInvokeResponse)
def invoke_template_endpoint(
    template_id: str,
    request: Request,
    req: TemplateInvokeRequest = Body(default_factory=TemplateInvokeRequest),
    db: Session = Depends(get_db),
) -> TemplateInvokeResponse | JSONResponse:
    tpl = get_template(db, template_id)
    cmd_text = tpl.command_text
    db.rollback()

    res = interpret_and_plan(
        db=db,
        request=request,
        text=cmd_text,
        session_id=req.session_id,
        timezone_name=req.timezone,
        input_source="manual_text",
        force_new_plan=True,
    )
    if isinstance(res, JSONResponse):
        return res
    return TemplateInvokeResponse(
        template_id=template_id,
        outcome=res.outcome,
        message=res.message,
        spoken_feedback=res.spoken_feedback,
        plan=res.plan,
    )


# --- Bounded Compensating Undo ---


@router.get("/undo/eligible", response_model=list[UndoEligibleTargetResponse])
def list_undo_eligible_endpoint(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[UndoEligibleTargetResponse]:
    return [UndoEligibleTargetResponse(**item) for item in list_eligible_undo_targets(db, limit=limit)]


@router.post("/undo/propose", response_model=ConfirmationProposalResponse)
def propose_undo_endpoint(
    req: UndoProposeRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> ConfirmationProposalResponse:
    settings = _app_settings(request)
    session_scope = resolve_session_scope(request, settings, _demo_auth(request))
    now_utc = datetime.now(timezone.utc)
    with transactional_session(db):
        binding, ev = build_undo_proposal_binding(
            db,
            req.action_id,
            expected_target_revision=req.expected_target_revision,
            expected_target_updated_at=req.expected_target_updated_at,
            cancel_linked_reminders=req.cancel_linked_reminders,
        )
        if not ev.eligible:
            err_code = (
                "CONFIRMATION_TARGET_MISSING"
                if ev.reason_code == "TARGET_NOT_FOUND"
                else (
                    "ALREADY_REVERTED"
                    if ev.already_reverted
                    else (ev.reason_code or "CONFIRMATION_TARGET_CHANGED")
                )
            )
            raise ConfirmationProposalError(
                ev.explanation or "Selected record is no longer eligible for undo.",
                code=err_code,
                details={"action_id": req.action_id, "reason_code": ev.reason_code},
                recovery_hint="Refresh eligible undo targets or select a valid cancellation option.",
            )

        title_lbl = binding.get("target_title") or binding.get("target_type") or "record"
        rev_lbl = binding.get("target_revision")
        prop = create_confirmation_proposal(
            db,
            session_scope=session_scope,
            operation_type="undo",
            decision="undo",
            target_record_id=req.action_id,
            expected_record_revision=binding["state_fingerprint"],
            target_binding=binding,
            cancel_linked_reminders=req.cancel_linked_reminders,
            summary_en=(
                f"Undo '{title_lbl}' ({binding['target_type']} revision {rev_lbl}: "
                f"{binding.get('operation', 'revert')})."
            ),
            summary_hi=(
                f"'{title_lbl}' ({binding['target_type']} संशोधन {rev_lbl}) को वापस लें।"
            ),
            ttl_seconds=settings.confirmation_ttl_seconds,
            now_utc=now_utc,
        )
        return _serialize_confirmation_proposal(prop)


@router.post("/undo", response_model=UndoExecuteResponse)
def execute_undo_endpoint(req: UndoExecuteRequest, db: Session = Depends(get_db)) -> UndoExecuteResponse:
    with transactional_session(db):
        res = execute_compensating_undo(
            db,
            action_id=req.action_id,
            expected_target_updated_at=req.expected_target_updated_at,
            expected_target_revision=req.expected_target_revision,
            cancel_linked_reminders=req.cancel_linked_reminders,
        )
        if res.get("status") == "completed" and res.get("target_id"):
            invalidate_undo_proposals_for_target(db, res["target_id"])
        return UndoExecuteResponse(**res)


# --- Data Portability (Export & Import) ---


@router.get("/export/bundle")
def export_bundle_endpoint(db: Session = Depends(get_db)) -> JSONResponse:
    bundle = export_user_data_json(db)
    return JSONResponse(
        content=bundle,
        headers={"Content-Disposition": 'attachment; filename="autocore-export.json"'},
    )


@router.get("/export/csv/{entity_type}")
def export_csv_endpoint(entity_type: str, db: Session = Depends(get_db)) -> Response:
    csv_text = export_entities_csv(db, entity_type)
    safe_name = sanitize_single_line_text(entity_type, 32).lower()
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="autocore-{safe_name}.csv"'},
    )


def _payload_too_large_error() -> AutoCoreError:
    return AutoCoreError(
        code="PAYLOAD_TOO_LARGE",
        message=f"Import payload exceeds maximum size of {MAX_IMPORT_BYTES} bytes.",
        status_code=413,
        recoverable=False,
    )


async def _read_import_body(request: Request) -> tuple[Any, bool | None, str | None, str | None]:
    cl_raw = request.headers.get("content-length")
    if cl_raw is not None:
        cl_clean = cl_raw.strip()
        if not cl_clean.isdigit():
            raise ValidationDomainError("Invalid Content-Length header.")
        if int(cl_clean) > MAX_IMPORT_BYTES:
            raise _payload_too_large_error()

    buf = bytearray()
    async for chunk in request.stream():
        if not chunk:
            continue
        if len(buf) + len(chunk) > MAX_IMPORT_BYTES:
            del buf
            raise _payload_too_large_error()
        buf.extend(chunk)

    if not buf:
        raise ValidationDomainError("Import payload cannot be empty.")

    try:
        parsed = json.loads(bytes(buf).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValidationDomainError("Invalid UTF-8 JSON import payload.") from exc
    finally:
        del buf

    if isinstance(parsed, dict) and "bundle" in parsed and "schema_version" not in parsed:
        unknown_keys = set(parsed.keys()) - {
            "bundle",
            "replace_existing",
            "expected_preview_hash",
            "preview_id",
        }
        if unknown_keys:
            raise ValidationDomainError(
                f"Unexpected import wrapper field(s): {', '.join(sorted(unknown_keys))}."
            )
        replace_opt = (
            parse_strict_bool(parsed["replace_existing"], "replace_existing")
            if "replace_existing" in parsed
            else None
        )
        hash_opt: str | None = None
        if "expected_preview_hash" in parsed and parsed["expected_preview_hash"] is not None:
            raw_hash = parsed["expected_preview_hash"]
            if not isinstance(raw_hash, str) or not raw_hash.strip():
                raise ValidationDomainError("Field 'expected_preview_hash' must be a non-empty string.")
            hash_opt = raw_hash.strip()
        pid_opt: str | None = None
        if "preview_id" in parsed and parsed["preview_id"] is not None:
            raw_pid = parsed["preview_id"]
            if not isinstance(raw_pid, str) or not raw_pid.strip():
                raise ValidationDomainError("Field 'preview_id' must be a non-empty string.")
            pid_opt = raw_pid.strip()
        return parsed["bundle"], replace_opt, hash_opt, pid_opt
    return parsed, None, None, None


@router.post("/import/preview", response_model=ImportPreviewResponse)
async def preview_import_endpoint(
    request: Request,
    replace_existing: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> ImportPreviewResponse:
    query_replace: bool | None = None
    if replace_existing is not None:
        if replace_existing == "true":
            query_replace = True
        elif replace_existing == "false":
            query_replace = False
        else:
            parse_strict_bool(replace_existing, "replace_existing")

    payload, body_replace, _, _ = await _read_import_body(request)
    eff_replace = body_replace if body_replace is not None else query_replace
    settings = _app_settings(request)
    session_scope = resolve_session_scope(request, settings, _demo_auth(request))
    if db.in_transaction():
        db.rollback()
    res = preview_import_json(
        db,
        payload,
        session_scope=session_scope,
        replace_existing=eff_replace,
        ttl_seconds=settings.confirmation_ttl_seconds,
    )
    return ImportPreviewResponse(**res)


@router.post("/import/apply", response_model=ImportApplyResponse)
async def apply_import_endpoint(
    request: Request,
    replace_existing: str | None = Query(default=None),
    expected_preview_hash: str | None = Query(default=None, max_length=128),
    preview_id: str | None = Query(default=None, max_length=64),
    db: Session = Depends(get_db),
) -> ImportApplyResponse:
    query_replace: bool | None = None
    if replace_existing is not None:
        if replace_existing == "true":
            query_replace = True
        elif replace_existing == "false":
            query_replace = False
        else:
            parse_strict_bool(replace_existing, "replace_existing")

    payload, body_replace, body_hash, body_preview_id = await _read_import_body(request)
    replace_flag = body_replace if body_replace is not None else (query_replace if query_replace is not None else False)
    eff_hash = body_hash if body_hash is not None else (expected_preview_hash.strip() if expected_preview_hash else None)
    eff_preview_id = body_preview_id if body_preview_id is not None else (preview_id.strip() if preview_id else None)
    settings = _app_settings(request)
    session_scope = resolve_session_scope(request, settings, _demo_auth(request))
    if db.in_transaction():
        db.rollback()
    res = apply_import_json(
        db,
        payload,
        replace_existing=replace_flag,
        expected_preview_hash=eff_hash,
        preview_id=eff_preview_id,
        session_scope=session_scope,
    )
    return ImportApplyResponse(**res)

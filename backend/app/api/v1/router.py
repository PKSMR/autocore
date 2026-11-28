from __future__ import annotations

from collections.abc import AsyncGenerator
from datetime import datetime, timezone
import hmac

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import desc, select, text
from sqlalchemy.orm import Session
from starlette.formparsers import MultiPartException, MultiPartParser

from app.connectors.local_calendar import generate_ics_content
from app.connectors.registry import get_connector_registry
from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError, PolicyRejectionError, StalePlanVersionError, ValidationDomainError
from app.core.security import (
    DEMO_SESSION_COOKIE_NAME,
    DemoSessionManager,
    is_https_request,
    is_request_authenticated,
    sanitize_single_line_text,
)
from app.intelligence.llm_adapter import get_intelligence_service
from app.orchestration.engine import execute_plan, record_plan_approvals, retry_failed_action
from app.persistence.database import get_db, transactional_session
from app.persistence.models import (
    CalendarEvent,
    CommunicationDraft,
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
    AuthSessionCreateRequest,
    AuthSessionResponse,
    CalendarEventResponse,
    CapabilitiesResponse,
    ClarificationResolveRequest,
    CommunicationDraftResponse,
    ContactCreateRequest,
    ContactResponse,
    ContactUpdateRequest,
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
    TranscriptionResponse,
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


# --- Intent Interpretation & Contextual Corrections ---


@router.post("/commands/interpret", response_model=InterpretResponse)
def interpret_command(
    req: InterpretRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> InterpretResponse | JSONResponse:
    settings = _app_settings(request)
    clean_text = sanitize_single_line_text(req.text, settings.max_command_chars)
    if not clean_text:
        raise ValidationDomainError("Command text cannot be empty.")

    # Phase 1 (read-only snapshot, no SQLite BEGIN IMMEDIATE write lock held during slow LLM I/O)
    prefs = db.scalars(select(InstallationPreference).limit(1)).first()
    tz_name = req.timezone or (prefs.timezone if prefs else None) or settings.default_timezone
    existing_session = db.get(ConversationSession, req.session_id) if req.session_id else None
    snap_plan_id: str | None = None
    snap_plan_version: int | None = None
    active_context: dict | None = None
    if existing_session is not None and not req.force_new_plan and existing_session.active_plan_id:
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
        raise PolicyRejectionError(
            intel.unsupported_reason or "This request is not supported by AutoCore."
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
        session = db.get(ConversationSession, req.session_id) if req.session_id else None
        if session is None:
            session = ConversationSession(title=clean_text[:80])
            db.add(session)
            db.flush()

        active_plan: Plan | None = None
        if not req.force_new_plan and snap_plan_id:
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
    db: Session = Depends(get_db),
) -> list[CalendarEventResponse]:
    events = list(
        db.scalars(select(CalendarEvent).order_by(CalendarEvent.start_at_utc).limit(limit)).all()
    )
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
        created_at=e.created_at,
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


@router.get("/preferences", response_model=PreferencesResponse)
def get_preferences(db: Session = Depends(get_db)) -> PreferencesResponse:
    with transactional_session(db):
        p = _get_or_create_preferences(db)
        return PreferencesResponse(
            timezone=p.timezone,
            preferred_language=p.preferred_language,
            tts_enabled=p.tts_enabled,
            text_scale=p.text_scale,
            reduced_motion=p.reduced_motion,
            demo_mode_enabled=p.demo_mode_enabled,
        )


@router.patch("/preferences", response_model=PreferencesResponse)
def update_preferences(req: PreferencesUpdateRequest, db: Session = Depends(get_db)) -> PreferencesResponse:
    with transactional_session(db):
        p = _get_or_create_preferences(db)
        if req.timezone is not None:
            from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
            try:
                ZoneInfo(req.timezone)
                p.timezone = req.timezone
            except ZoneInfoNotFoundError as exc:
                raise ValidationDomainError(f"Unknown timezone: {req.timezone}") from exc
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
        db.flush()
        return PreferencesResponse(
            timezone=p.timezone,
            preferred_language=p.preferred_language,
            tts_enabled=p.tts_enabled,
            text_scale=p.text_scale,
            reduced_motion=p.reduced_motion,
            demo_mode_enabled=p.demo_mode_enabled,
        )

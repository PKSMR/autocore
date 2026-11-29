from __future__ import annotations

import logging
import mimetypes
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.v1.router import router as v1_router
from app.core.config import Settings, get_settings, validate_runtime_security
from app.core.errors import register_exception_handlers
from app.core.security import DemoSessionManager, OriginAndRateLimitMiddleware, SecurityHeadersMiddleware
from app.intelligence.llm_adapter import get_intelligence_service
from app.orchestration.engine import reconcile_interrupted_executions
from app.persistence import database as db_module
from app.persistence.database import get_engine, get_session_factory, init_engine, transactional_session
from app.speech.engine import get_speech_service, sweep_orphaned_stt_temp_files

logger = logging.getLogger(__name__)
mimetypes.add_type("application/manifest+json", ".webmanifest")


def run_alembic_migrations(database_url: str | None = None) -> None:
    """Safely upgrade database schema via Alembic on startup without destroying existing data."""
    backend_dir = Path(__file__).resolve().parents[1]
    alembic_ini = backend_dir / "alembic.ini"
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("script_location", str(backend_dir / "migrations"))
    if database_url:
        cfg.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(cfg, "head")


@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    settings = getattr(app_instance.state, "custom_settings", None) or get_settings()
    validate_runtime_security(settings)
    sweep_orphaned_stt_temp_files()
    init_engine(settings.database_url)
    run_alembic_migrations(settings.database_url)
    get_engine()
    session_factory = get_session_factory()
    with session_factory() as db:
        with transactional_session(db):
            reconcile_interrupted_executions(db)
    if settings.stt_enabled and settings.env != "test":
        try:
            get_speech_service().warmup_async()
        except Exception:
            logger.warning("Background speech warmup could not be started.", exc_info=True)
    try:
        yield
    finally:
        try:
            get_speech_service().shutdown()
        except Exception:
            pass
        try:
            intel = get_intelligence_service()
            close_fn = getattr(intel, "close", None) or getattr(getattr(intel, "provider", None), "close", None)
            if callable(close_fn):
                close_fn()
        except Exception:
            pass
        try:
            dispose_fn = getattr(db_module, "dispose_engine", None)
            if callable(dispose_fn):
                dispose_fn()
            else:
                get_engine().dispose()
        except Exception:
            pass


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    validate_runtime_security(cfg)
    mimetypes.add_type("application/manifest+json", ".webmanifest")
    app = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        description="AutoCore — Voice-first local-first AI orchestration and digital accessibility backend.",
        docs_url="/docs" if cfg.expose_diagnostics else None,
        redoc_url="/redoc" if cfg.expose_diagnostics else None,
        openapi_url="/openapi.json" if cfg.expose_diagnostics else None,
        lifespan=lifespan,
    )
    app.state.custom_settings = cfg

    demo_auth = DemoSessionManager(
        cfg.demo_access_token,
        ttl_seconds=cfg.demo_session_ttl_seconds,
    )
    app.state.demo_auth = demo_auth
    app.state.interpret_sem = threading.BoundedSemaphore(max(1, cfg.llm_max_concurrent_interpretations))

    register_exception_handlers(app)

    static_dir = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    has_frontend_dist = static_dir.exists() and static_dir.is_dir()

    # Middleware order (Starlette wraps last-added outermost):
    # SecurityHeadersMiddleware MUST be outermost so 401/403/429 responses also receive security headers.
    allow_origins = [o for o in cfg.cors_origins if o != "*"]
    app.add_middleware(
        OriginAndRateLimitMiddleware,
        settings=cfg,
        demo_auth=demo_auth,
        has_frontend_dist=has_frontend_dist,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allow_origins,
        allow_credentials=bool(allow_origins),
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "X-AutoCore-Demo-Token", "Content-Type", "Accept"],
    )
    app.add_middleware(SecurityHeadersMiddleware)

    app.include_router(v1_router)

    harness_dir = Path(__file__).resolve().parent / "harness"
    harness_path = harness_dir / "index.html"
    harness_js_path = harness_dir / "harness.js"
    if cfg.expose_diagnostics and harness_path.exists():
        @app.get("/harness", include_in_schema=False)
        def serve_harness() -> FileResponse:
            return FileResponse(harness_path)

        if harness_js_path.exists():
            @app.get("/harness/harness.js", include_in_schema=False)
            def serve_harness_js() -> FileResponse:
                return FileResponse(harness_js_path, media_type="application/javascript; charset=utf-8")

    # Optionally serve built frontend static bundle when present; otherwise fall back to harness in diagnostics mode
    if has_frontend_dist:
        app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="frontend")
    elif cfg.expose_diagnostics and harness_path.exists():
        @app.get("/", include_in_schema=False)
        def serve_root_harness() -> FileResponse:
            return FileResponse(harness_path)

    return app


app = create_app()

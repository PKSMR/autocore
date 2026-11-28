from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.v1.router import router as v1_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.security import OriginAndRateLimitMiddleware, SecurityHeadersMiddleware
from app.orchestration.engine import reconcile_interrupted_executions
from app.persistence.database import get_engine, get_session_factory, init_engine, transactional_session

logger = logging.getLogger(__name__)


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
    init_engine(settings.database_url)
    run_alembic_migrations(settings.database_url)
    get_engine()
    session_factory = get_session_factory()
    with session_factory() as db:
        with transactional_session(db):
            reconcile_interrupted_executions(db)
    yield


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    app = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        description="AutoCore — Voice-first local-first AI orchestration and digital accessibility backend.",
        lifespan=lifespan,
    )
    if settings is not None:
        app.state.custom_settings = settings

    register_exception_handlers(app)

    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(OriginAndRateLimitMiddleware, settings=cfg)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Accept"],
    )

    app.include_router(v1_router)

    harness_path = Path(__file__).resolve().parent / "harness" / "index.html"
    if cfg.expose_diagnostics and harness_path.exists():
        @app.get("/harness", include_in_schema=False)
        def serve_harness() -> FileResponse:
            return FileResponse(harness_path)

    # Optionally serve built frontend static bundle when present; otherwise fall back to harness in diagnostics mode
    static_dir = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if static_dir.exists() and static_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="frontend")
    elif cfg.expose_diagnostics and harness_path.exists():
        @app.get("/", include_in_schema=False)
        def serve_root_harness() -> FileResponse:
            return FileResponse(harness_path)

    return app


app = create_app()

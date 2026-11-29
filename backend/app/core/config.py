from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment without requiring secrets."""

    model_config = SettingsConfigDict(
        env_prefix="AUTOCORE_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    app_name: str = "AutoCore"
    app_version: str = "0.1.0"
    env: Literal["development", "test", "production"] = "development"
    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"
    default_timezone: str = "Asia/Kolkata"
    allowed_origins: str = (
        "http://127.0.0.1:5173,http://localhost:5173,"
        "http://127.0.0.1:8000,http://localhost:8000,"
        "http://127.0.0.1:4173,http://localhost:4173"
    )
    expose_diagnostics: bool = True

    # Persistence
    database_url: str = "sqlite:///./data/autocore.db"

    # Speech-to-Text (local Faster-Whisper CPU INT8)
    stt_enabled: bool = True
    stt_model: str = "Systran/faster-whisper-small"
    stt_device: str = "cpu"
    stt_compute_type: str = "int8"
    stt_cache_dir: str = "./models/whisper"
    stt_download_on_startup: bool = False
    stt_beam_size: int = 3
    stt_vad_filter: bool = True

    # Local LLM (Provider-independent adapter — LiquidAI LFM3-1.7B)
    llm_provider: Literal["llama_server", "disabled"] = "llama_server"
    llm_base_url: str = "http://127.0.0.1:8080"
    llm_model_name: str = "LFM3-1.7B-Q4_K_M.gguf"
    llm_model_path: str = "./models/llm/LFM3-1.7B-Q4_K_M.gguf"
    llm_timeout_seconds: float = 25.0
    llm_max_tokens: int = 600
    llm_context_size: int = 2048
    enable_deterministic_fast_path: bool = True

    # Resource & Security Bounds
    max_audio_bytes: int = 10 * 1024 * 1024  # 10 MB
    max_audio_seconds: int = 60
    stt_max_concurrent_transcriptions: int = 1
    stt_timeout_seconds: float = 30.0
    stt_max_upload_parts: int = 5
    llm_max_concurrent_interpretations: int = 8
    max_command_chars: int = 1000
    max_actions_per_plan: int = 10
    max_retry_attempts: int = 2
    rate_limit_per_minute: int = 120
    demo_auth_rate_limit_per_minute: int = 10
    demo_session_ttl_seconds: int = 8 * 3600
    confirmation_ttl_seconds: int = Field(default=300, ge=1)
    protected_demo_mode: bool = False
    trusted_proxy_headers: bool = False
    trusted_proxy_ips: str = ""
    demo_access_token: str = Field(default="", repr=False)
    default_event_duration_minutes: int = 60

    # Optional external integrations (disabled in keyless standalone mode)
    google_oauth_client_id: str = Field(default="", repr=False)
    google_oauth_client_secret: str = Field(default="", repr=False)

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def trusted_proxies(self) -> set[str]:
        return {p.strip() for p in self.trusted_proxy_ips.split(",") if p.strip()}

    @property
    def sqlite_path(self) -> Path | None:
        if self.database_url.startswith("sqlite:///"):
            raw = self.database_url.removeprefix("sqlite:///")
            if raw == ":memory:":
                return None
            return Path(raw)
        return None


def validate_runtime_security(settings: Settings) -> None:
    """Fail closed when protected demo or production settings are unsafe or incomplete."""
    if settings.protected_demo_mode:
        if not (settings.demo_access_token or "").strip():
            raise ValueError(
                "protected_demo_mode=True requires a non-empty AUTOCORE_DEMO_ACCESS_TOKEN."
            )
        if settings.expose_diagnostics:
            raise ValueError(
                "protected_demo_mode=True cannot run with expose_diagnostics=True."
            )
    if settings.env == "production" and settings.expose_diagnostics:
        raise ValueError("Production mode cannot run with expose_diagnostics=True.")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()

"""Application settings.

Every value can be overridden with a ``NEXUS_``-prefixed environment
variable (``NEXUS_DATABASE_URL``, ``NEXUS_DEBUG``, ...) so the same image
runs unchanged in dev, docker and production.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Process-wide configuration for the API gateway."""

    model_config = SettingsConfigDict(env_prefix="NEXUS_", env_file=".env", extra="ignore")

    app_name: str = "NexusHub API"
    debug: bool = False
    database_url: str = "sqlite:///./nexushub.db"
    cors_origins: list[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    default_page_size: int = 20
    #: Allow ``POST /v1/api-keys`` without credentials while the key table
    #: is completely empty. Disable it once the deployment is claimed, or
    #: from the start when keys are minted with ``nexushub-api create-key``.
    allow_key_bootstrap: bool = True
    #: Apply pending schema migrations at startup. Disable when running
    #: several workers and migrate once beforehand (``nexushub-api migrate``).
    auto_migrate: bool = True
    #: Authenticated requests per minute per API key (0 disables).
    rate_limit_per_minute: int = Field(default=600, ge=0)
    #: Log format for ``nexushub-api serve``: human-readable text or JSON lines.
    log_format: Literal["text", "json"] = "text"
    #: Log level for ``nexushub-api serve``.
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    #: Expose Prometheus metrics at GET /metrics.
    metrics_enabled: bool = False
    #: When set, /metrics requires ``Authorization: Bearer <token>``.
    metrics_token: str | None = None
    #: Wall-clock budget for one run, model and tool calls included (0 disables).
    run_timeout_seconds: float = Field(default=600, ge=0)
    #: Largest accepted request body in bytes; larger bodies get 413 (0 disables).
    max_request_bytes: int = Field(default=1_048_576, ge=0)
    #: Run creations (sync or streamed) per minute per API key (0 disables).
    run_rate_limit_per_minute: int = Field(default=60, ge=0)

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_level(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

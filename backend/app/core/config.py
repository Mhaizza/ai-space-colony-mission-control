"""Application settings and environment configuration loading."""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Self
from urllib.parse import urlparse

from pydantic import (
    Field,
    ModelWrapValidatorHandler,
    PrivateAttr,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import InitErrorDetails
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.auth_mode import AuthMode
from app.core.rate_limit_backend import RateLimitBackend
from app.mission.principal_registry import (
    PrincipalRegistry,
    RegistryValidationError,
    parse_principal_registry_json,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENV_FILE = BACKEND_ROOT / ".env"
LOCAL_AUTH_TOKEN_MIN_LENGTH = 50
LOCAL_AUTH_TOKEN_PLACEHOLDERS = frozenset(
    {
        "change-me",
        "changeme",
        "replace-me",
        "replace-with-strong-random-token",
    },
)


class RegistryConfigurationError(RuntimeError):
    """Static failure category; do not wrap a raw registry in Pydantic input_value."""

    def __init__(self, category: str) -> None:
        super().__init__(f"MC_PRINCIPAL_REGISTRY_JSON: {category}")


def _validated_registry(raw: object, *, require_explicit: bool = False) -> PrincipalRegistry:
    try:
        return parse_principal_registry_json(raw, require_explicit=require_explicit)
    except RegistryValidationError as exc:
        # RuntimeError deliberately escapes Pydantic's raw-input ValidationError wrapper.
        raise RegistryConfigurationError(exc.category) from None


@dataclass(frozen=True, slots=True)
class GitHubAdapterConfig:
    """One validated transport, D5 probe target and policy snapshot."""

    token: str = field(repr=False)
    registry: PrincipalRegistry = field(repr=False)
    project_owner: str
    project_number: int
    self_owner: str
    self_repo: str
    mission_control_owner: str
    mission_control_repo: str
    run_startup_probes: bool
    poll_interval_seconds: int

    @property
    def mission_control_enabled(self) -> bool:
        return bool(self.mission_control_owner and self.mission_control_repo)

    def matches(self, current: GitHubAdapterConfig) -> bool:
        # Post-validation assignments/model_copy can bypass Pydantic, including
        # values that compare equal across types (e.g. 4.0 == 4, 1 == True).
        return self.registry is current.registry and all(
            type(getattr(self, item.name)) is type(getattr(current, item.name))
            and getattr(self, item.name) == getattr(current, item.name)
            for item in fields(self)
        )


class Settings(BaseSettings):
    """Typed runtime configuration sourced from environment variables."""

    model_config = SettingsConfigDict(
        # Load `backend/.env` regardless of current working directory.
        # (Important when running uvicorn from repo root or via a process manager.)
        env_file=[DEFAULT_ENV_FILE, ".env"],
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: str = "dev"
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/openclaw_agency"

    # Auth mode: "clerk" for Clerk JWT auth, "local" for shared bearer token auth.
    auth_mode: AuthMode
    local_auth_token: str = ""

    # ADR-23 D8: inherited write/action routes must remain hard-disabled.
    # Startup fails closed when mutating routes are present and this is false.
    mutations_hard_disabled: bool = True

    # Slice 3: server-only GitHub adapter (ADR-23 D5). Empty PAT disables adapter.
    github_pat: str = ""
    github_project_owner: str = "Mhaizza"
    github_project_number: int = Field(default=4, ge=1)
    github_self_owner: str = "Mhaizza"
    github_self_repo: str = "ai-space-colony-sim"
    github_mission_control_owner: str = "Mhaizza"
    github_mission_control_repo: str = "ai-space-colony-mission-control"
    github_poll_interval_seconds: int = Field(default=15, ge=15, le=300)
    # Fail-closed startup probes are mandatory when the adapter is enabled.
    # Retained only so that an explicit attempt to disable them is rejected
    # (there is no supported bypass). Must be true whenever GITHUB_PAT is set.
    github_run_startup_probes: bool = True
    mc_principal_registry_json: str = Field(default="", repr=False, exclude=True)
    _principal_registry: PrincipalRegistry = PrivateAttr()
    _registry_source: str = PrivateAttr()
    _github_transport_source: str = PrivateAttr()
    _github_adapter_snapshot: GitHubAdapterConfig = PrivateAttr()
    # Slice 4 retention: purge tombstoned projection records older than N days.
    # Zero or negative disables the purge entirely.
    mc_retention_tombstone_days: int = 30

    # Slice 5A Checkpoint E: approval-domain lifecycle automation. Runs on
    # its own scheduled task, independent of the GitHub-adapter-gated
    # poller above (see app/mission/approval_reconciliation_scheduler.py).
    mc_approval_reconciliation_interval_seconds: int = Field(default=60, ge=15, le=300)
    mc_approval_reconciliation_batch_size: int = Field(default=200, ge=1, le=1000)
    # Default review-window duration for a first-observation automatic
    # trigger request (Human-approved Checkpoint E decision, Option 1).
    # Recreate successors instead preserve their predecessor's own
    # original TTL -- this setting applies only to the first request in a
    # trigger chain.
    mc_approval_default_expiration_seconds: int = Field(default=86400, ge=1)

    # Clerk auth (auth only; roles stored in DB)
    clerk_secret_key: str = ""
    clerk_api_url: str = "https://api.clerk.com"
    clerk_verify_iat: bool = True
    clerk_leeway: float = 10.0

    cors_origins: str = ""
    base_url: str = ""

    # Security response headers (set to blank to disable a specific header)
    security_header_x_content_type_options: str = "nosniff"
    security_header_x_frame_options: str = "DENY"
    security_header_referrer_policy: str = "strict-origin-when-cross-origin"
    security_header_permissions_policy: str = ""

    # Webhook payload size limit in bytes (default 1 MB).
    webhook_max_payload_bytes: int = 1_048_576

    # Rate limiting
    rate_limit_backend: RateLimitBackend = RateLimitBackend.MEMORY
    rate_limit_redis_url: str = ""

    # Trusted reverse-proxy IPs/CIDRs for client-IP extraction from
    # Forwarded / X-Forwarded-For headers.  Comma-separated.
    # Leave empty to always use the direct peer address.
    trusted_proxies: str = ""

    # Database lifecycle
    db_auto_migrate: bool = False

    # RQ queueing / dispatch
    rq_redis_url: str = "redis://localhost:6379/0"
    rq_queue_name: str = "default"
    rq_dispatch_throttle_seconds: float = 15.0
    rq_dispatch_max_retries: int = 3
    rq_dispatch_retry_base_seconds: float = 10.0
    rq_dispatch_retry_max_seconds: float = 120.0

    # OpenClaw gateway runtime compatibility
    gateway_min_version: str = "2026.02.9"

    # Logging
    log_level: str = "INFO"
    log_format: str = "text"
    log_use_utc: bool = False
    request_log_slow_ms: int = Field(default=1000, ge=0)
    request_log_include_health: bool = False

    @property
    def github_adapter_enabled(self) -> bool:
        """Adapter is active only when a server-only PAT is configured."""
        return bool(self.github_pat.strip())

    @field_validator("mc_principal_registry_json", mode="before")
    @classmethod
    def _check_registry_input(cls, value: object) -> object:
        # Validate the actual raw input before string coercion/type errors can echo it.
        _validated_registry(value)
        return value

    @property
    def principal_registry(self) -> PrincipalRegistry:
        """Return the one validated snapshot. No runtime reparse or hot reload."""
        source = getattr(self, "_registry_source", None)
        if (
            source is None
            or self.mc_principal_registry_json != source
            or self.github_pat != getattr(self, "_github_transport_source", None)
            or (self.github_adapter_enabled and not source.strip())
        ):
            raise RegistryConfigurationError("registry_not_validated_for_adapter")
        return self._principal_registry

    def _capture_adapter_config(self, registry: PrincipalRegistry) -> GitHubAdapterConfig:
        return GitHubAdapterConfig(
            token=self.github_pat,
            registry=registry,
            project_owner=self.github_project_owner,
            project_number=self.github_project_number,
            self_owner=self.github_self_owner,
            self_repo=self.github_self_repo,
            mission_control_owner=self.github_mission_control_owner,
            mission_control_repo=self.github_mission_control_repo,
            run_startup_probes=self.github_run_startup_probes,
            poll_interval_seconds=self.github_poll_interval_seconds,
        )

    @property
    def github_adapter_config(self) -> GitHubAdapterConfig:
        """Return the validated immutable config; reject any live target/policy drift."""
        registry = self.principal_registry
        snapshot: GitHubAdapterConfig | None = getattr(self, "_github_adapter_snapshot", None)
        if snapshot is None or not snapshot.matches(self._capture_adapter_config(registry)):
            raise RegistryConfigurationError("adapter_config_restart_required")
        return snapshot

    @model_validator(mode="after")
    def _defaults(self) -> Self:
        self._principal_registry = _validated_registry(
            self.mc_principal_registry_json, require_explicit=self.github_adapter_enabled
        )
        self._registry_source = self.mc_principal_registry_json
        self._github_transport_source = self.github_pat
        if self.auth_mode == AuthMode.CLERK:
            if not self.clerk_secret_key.strip():
                raise ValueError(
                    "CLERK_SECRET_KEY must be set and non-empty when AUTH_MODE=clerk.",
                )
        elif self.auth_mode == AuthMode.LOCAL:
            token = self.local_auth_token.strip()
            if (
                not token
                or len(token) < LOCAL_AUTH_TOKEN_MIN_LENGTH
                or token.lower() in LOCAL_AUTH_TOKEN_PLACEHOLDERS
            ):
                raise ValueError(
                    "LOCAL_AUTH_TOKEN must be at least 50 characters and non-placeholder when AUTH_MODE=local.",
                )

        if not self.mutations_hard_disabled:
            raise ValueError(
                "MUTATIONS_HARD_DISABLED must be true. Write/action routes cannot be "
                "enabled without an ADR-23 revision (D8).",
            )

        if self.github_pat.strip():
            # No startup-probe bypass: exact scope + capability probes must always
            # run before any adapter activity (ADR-23 D5, fail-closed startup).
            if not self.github_run_startup_probes:
                raise ValueError(
                    "GITHUB_RUN_STARTUP_PROBES cannot be disabled while the GitHub "
                    "adapter is enabled (GITHUB_PAT set). Startup scope/capability "
                    "probes are mandatory and fail-closed (ADR-23 D5).",
                )

        base_url = self.base_url.strip()
        if not base_url:
            raise ValueError("BASE_URL must be set and non-empty.")
        parsed_base_url = urlparse(base_url)
        if parsed_base_url.scheme not in {"http", "https"} or not parsed_base_url.netloc:
            raise ValueError(
                "BASE_URL must be an absolute http(s) URL (e.g. http://localhost:8000).",
            )
        self.base_url = base_url.rstrip("/")

        # Rate-limit: fall back to rq_redis_url if using redis backend
        # with no explicit rate-limit URL. If both are blank, fail fast
        # with a clear configuration error.
        if (
            self.rate_limit_backend == RateLimitBackend.REDIS
            and not self.rate_limit_redis_url.strip()
        ):
            fallback_url = self.rq_redis_url.strip()
            if not fallback_url:
                raise ValueError(
                    "RATE_LIMIT_REDIS_URL or RQ_REDIS_URL must be set and non-empty "
                    "when RATE_LIMIT_BACKEND=redis.",
                )
            self.rate_limit_redis_url = fallback_url

        # In dev, default to applying Alembic migrations at startup to avoid
        # schema drift (e.g. missing newly-added columns).
        if "db_auto_migrate" not in self.model_fields_set and self.environment == "dev":
            self.db_auto_migrate = True
        self._github_adapter_snapshot = self._capture_adapter_config(self._principal_registry)
        return self

    @model_validator(mode="wrap")
    @classmethod
    def _redact_settings_errors(cls, value: Any, handler: ModelWrapValidatorHandler[Self]) -> Self:
        try:
            return handler(value)
        except ValidationError as exc:
            # Other settings failures (e.g. the unchanged D5 probe requirement)
            # may contain the entire Settings input, including an otherwise valid
            # registry. Replace the raw Pydantic input/context before it can escape.
            raw_registry = (
                value.get("mc_principal_registry_json") if isinstance(value, dict) else None
            )
            if not isinstance(raw_registry, str) or not raw_registry.strip():
                raise
            errors: list[InitErrorDetails] = []
            for detail in exc.errors(include_input=False, include_context=False, include_url=False):
                location = detail["loc"]
                field = location[0] if location and location[0] in cls.model_fields else "settings"
                if detail["msg"].startswith(
                    "Value error, GITHUB_RUN_STARTUP_PROBES cannot be disabled"
                ):
                    field = "GITHUB_RUN_STARTUP_PROBES"
                errors.append(
                    {
                        "type": "value_error",
                        "loc": (field,),
                        "input": "[REDACTED]",
                        "ctx": {"error": ValueError("invalid settings")},
                    }
                )
            raise ValidationError.from_exception_data("Settings", errors) from None


settings = Settings()

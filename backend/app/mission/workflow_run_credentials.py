"""Internal run credential services. Caller owns transactions and the UTC clock."""

from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from hmac import compare_digest
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import update
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.auth import LOCAL_AUTH_USER_ID, AuthContext
from app.mission.workflow_actor_types import WorkflowActor, WorkflowActorError, validate_ai_scope
from app.mission.workflow_human_identity import resolve_workflow_human
from app.models.mc_approval import McPrincipal, McPrincipalRole
from app.models.mc_workflow_identity import McWorkflowRunGrant

_TOKEN = re.compile(
    r"mc-run-v1\.([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.([0-9a-f]{64})",
    re.ASCII,
)


class RunGrantRequest(BaseModel):
    """Server-internal grant specification, not a new public API request."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    principal_id: UUID
    actor_class: Literal["worker", "reviewer"]
    run_id: UUID
    mission_id: UUID
    repo_id: int = Field(gt=0)
    card: int = Field(gt=0)
    worker_slug: str
    role_slug: str
    allowed_record_types: frozenset[str]
    ttl_seconds: int = Field(default=900, ge=1, le=3600)


@dataclass(frozen=True, slots=True)
class IssuedRunCredential:
    """Token returned once to trusted caller; never rendered by repr."""

    grant_id: UUID
    token: str = field(repr=False)
    expires_at: datetime


def _clock(now: datetime) -> None:
    if not isinstance(now, datetime) or now.utcoffset() != timedelta(0):
        raise WorkflowActorError("invalid_grant")


def _stored_utc(value: datetime) -> datetime:
    # SQLite drops tzinfo from UTC-only storage. Never apply to caller timestamps.
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


async def _principal(
    session: AsyncSession, principal_id: UUID
) -> tuple[McPrincipal, frozenset[str]]:
    principal = await session.get(McPrincipal, principal_id, populate_existing=True)
    if principal is None:
        raise WorkflowActorError("principal_not_registered")
    if not principal.enabled:
        raise WorkflowActorError("principal_disabled")
    roles = (
        await session.exec(
            select(McPrincipalRole.role_slug).where(McPrincipalRole.principal_id == principal_id)
        )
    ).all()
    return principal, frozenset(roles)


def _issuer(principal: McPrincipal, roles: frozenset[str]) -> None:
    if (
        principal.principal_type != "human"
        or principal.trust_level != "trusted"
        or "human-owner" not in roles
        or principal.external_provider != "clerk"
        or not principal.external_subject
        or principal.external_subject == LOCAL_AUTH_USER_ID
    ):
        raise WorkflowActorError("principal_not_authorized")


async def issue_run_credential(
    auth: AuthContext, request: RunGrantRequest, session: AsyncSession, *, now: datetime
) -> IssuedRunCredential:
    """Flush a new grant; caller must commit before handing the token to a run."""
    _clock(now)
    human = await resolve_workflow_human(auth, session)
    validate_ai_scope(
        request.actor_class, request.worker_slug, request.role_slug, request.allowed_record_types
    )
    principal, roles = await _principal(session, request.principal_id)
    if principal.principal_type != "ai" or request.role_slug not in roles:
        raise WorkflowActorError("principal_not_authorized")
    secret = secrets.token_bytes(32).hex()
    grant = McWorkflowRunGrant(
        principal_id=request.principal_id,
        issued_by_principal_id=human.actor_id,
        actor_class=request.actor_class,
        run_id=request.run_id,
        mission_id=request.mission_id,
        repo_id=request.repo_id,
        card=request.card,
        worker_slug=request.worker_slug,
        role_slug=request.role_slug,
        allowed_record_types=sorted(request.allowed_record_types),
        secret_digest=hashlib.sha256(bytes.fromhex(secret)).hexdigest(),
        issued_at=now,
        expires_at=now + timedelta(seconds=request.ttl_seconds),
    )
    session.add(grant)
    await session.flush()
    return IssuedRunCredential(
        grant_id=grant.id, token=f"mc-run-v1.{grant.id}.{secret}", expires_at=grant.expires_at
    )


async def authenticate_run_credential(
    token: str, session: AsyncSession, *, now: datetime
) -> WorkflowActor:
    """Read persisted state and current roles, without caching or side effects."""
    _clock(now)
    match = _TOKEN.fullmatch(token) if isinstance(token, str) and len(token) == 111 else None
    if match is None:
        raise WorkflowActorError("invalid_credential")
    grant = await session.get(McWorkflowRunGrant, UUID(match.group(1)), populate_existing=True)
    if grant is None or not compare_digest(
        grant.secret_digest, hashlib.sha256(bytes.fromhex(match.group(2))).hexdigest()
    ):
        raise WorkflowActorError("invalid_credential")
    if grant.revoked_at is not None:
        raise WorkflowActorError("credential_revoked")
    if not _stored_utc(grant.issued_at) <= now < _stored_utc(grant.expires_at):
        raise WorkflowActorError("credential_expired")
    issuer, issuer_roles = await _principal(session, grant.issued_by_principal_id)
    _issuer(issuer, issuer_roles)
    principal, roles = await _principal(session, grant.principal_id)
    commands = frozenset(grant.allowed_record_types)
    validate_ai_scope(grant.actor_class, grant.worker_slug, grant.role_slug, commands)
    if principal.principal_type != "ai" or grant.role_slug not in roles:
        raise WorkflowActorError("principal_not_authorized")
    # The closed scope matrix limits this value before constructing the typed result.
    actor_class: Literal["worker", "reviewer"] = (
        "worker" if grant.actor_class == "worker" else "reviewer"
    )
    return WorkflowActor(
        actor_id=principal.id,
        actor_class=actor_class,
        run_id=grant.run_id,
        grant_id=grant.id,
        mission_id=grant.mission_id,
        repo_id=grant.repo_id,
        card=grant.card,
        worker_slug=grant.worker_slug,
        role_slug=grant.role_slug,
        allowed_record_types=commands,
        auth_provider="run_credential",
    )


async def revoke_run_credential(
    auth: AuthContext, grant_id: UUID, session: AsyncSession, *, now: datetime
) -> None:
    """Monotonic revoke, idempotent even if callers race; no revival path."""
    _clock(now)
    human = await resolve_workflow_human(auth, session)
    if await session.get(McWorkflowRunGrant, grant_id) is None:
        raise WorkflowActorError("invalid_credential")
    await session.exec(
        update(McWorkflowRunGrant)
        .where(col(McWorkflowRunGrant.id) == grant_id, col(McWorkflowRunGrant.revoked_at).is_(None))
        .values(revoked_at=now, revoked_by_principal_id=human.actor_id)
    )
    await session.flush()

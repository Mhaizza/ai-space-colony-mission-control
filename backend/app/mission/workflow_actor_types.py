"""Internal caller capabilities; not approval decisions or HTTP input models."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from app.mission.role_slugs import ROLE_SLUGS
from app.mission.types import ASSIGNMENT_WORKER_IDS

ActorErrorCode = Literal[
    "human_session_required",
    "principal_not_registered",
    "principal_disabled",
    "principal_not_authorized",
    "invalid_grant",
    "invalid_credential",
    "credential_expired",
    "credential_revoked",
    "scope_mismatch",
    "command_not_allowed",
    "review_context_required",
    "self_review_forbidden",
]


class WorkflowActorError(Exception):
    """Safe, closed codes without input credentials or external subjects."""

    def __init__(self, code: ActorErrorCode) -> None:
        self.code = code
        super().__init__(code)


def validate_ai_scope(actor_class: str, worker: str, role: str, commands: frozenset[str]) -> None:
    """One closed AI scope matrix shared by grant validation and command checks."""
    worker_ok = (
        actor_class == "worker"
        and worker in ASSIGNMENT_WORKER_IDS
        and role in ROLE_SLUGS
        and role not in {"human-owner", "qa-reviewer"}
        and commands == frozenset({"start_task"})
    )
    reviewer_ok = (
        actor_class == "reviewer"
        and worker == "chatgpt-reviewer"
        and role == "qa-reviewer"
        and commands == frozenset({"review_result"})
    )
    if not (worker_ok or reviewer_ok):
        raise WorkflowActorError("invalid_grant")


@dataclass(frozen=True, slots=True)
class WorkflowActor:
    """Trusted server result valid at authentication time; recheck before effects."""

    actor_id: UUID
    actor_class: Literal["worker", "reviewer", "human"]
    run_id: UUID | None
    grant_id: UUID | None
    mission_id: UUID | None
    repo_id: int | None
    card: int | None
    worker_slug: str
    role_slug: str
    allowed_record_types: frozenset[str]
    auth_provider: Literal["clerk", "run_credential"]

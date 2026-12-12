"""Pure caller/context scope checks; neither approval nor a writer execution gate."""

from dataclasses import dataclass
from uuid import UUID

from app.mission.workflow_actor_types import WorkflowActor, WorkflowActorError, validate_ai_scope
from app.mission.workflow_attestation_types import WorkflowEventPayload


@dataclass(frozen=True, slots=True)
class WorkflowCommandContext:
    """Trusted server workflow context, never supplied by the command caller."""

    mission_id: UUID
    repo_id: int
    card: int
    implementation_actor_id: UUID | None


@dataclass(frozen=True, slots=True)
class AuthorizedWorkflowCommand:
    """Scope checks passed at this instant. Reauthenticate before side effects."""

    actor: WorkflowActor
    payload: WorkflowEventPayload
    context: WorkflowCommandContext


def authorize_workflow_command(
    actor: WorkflowActor, payload: WorkflowEventPayload, context: WorkflowCommandContext
) -> AuthorizedWorkflowCommand:
    """Bind server-authenticated caller to claims, scope, and separation of duties."""
    if (
        str(actor.actor_id) != payload.actor_id
        or actor.actor_class != payload.actor_class
        or (str(actor.run_id) if actor.run_id else None) != payload.run_id
        or payload.repo_id != context.repo_id
        or payload.record["card"] != context.card
    ):
        raise WorkflowActorError("scope_mismatch")
    if actor.actor_class == "human":
        if (
            actor.auth_provider != "clerk"
            or actor.run_id is not None
            or actor.grant_id is not None
            or actor.worker_slug != "human"
            or actor.role_slug != "human-owner"
            or actor.allowed_record_types != frozenset({"human_approval"})
        ):
            raise WorkflowActorError("command_not_allowed")
    else:
        if (
            actor.mission_id != context.mission_id
            or actor.repo_id != context.repo_id
            or actor.card != context.card
        ):
            raise WorkflowActorError("scope_mismatch")
        if (
            actor.auth_provider != "run_credential"
            or actor.run_id is None
            or actor.grant_id is None
        ):
            raise WorkflowActorError("command_not_allowed")
        try:
            validate_ai_scope(
                actor.actor_class, actor.worker_slug, actor.role_slug, actor.allowed_record_types
            )
        except WorkflowActorError:
            raise WorkflowActorError("command_not_allowed") from None
    if (
        payload.record["type"] not in actor.allowed_record_types
        or payload.record["worker"] != actor.worker_slug
        or payload.record["role"] != actor.role_slug
    ):
        raise WorkflowActorError("command_not_allowed")
    if actor.actor_class == "reviewer":
        if context.implementation_actor_id is None:
            raise WorkflowActorError("review_context_required")
        if context.implementation_actor_id == actor.actor_id:
            raise WorkflowActorError("self_review_forbidden")
    return AuthorizedWorkflowCommand(actor=actor, payload=payload, context=context)

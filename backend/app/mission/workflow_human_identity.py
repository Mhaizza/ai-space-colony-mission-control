"""Additional workflow Human gate; leaves existing approval/auth behavior intact."""

from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.auth import LOCAL_AUTH_USER_ID, AuthContext
from app.core.auth_mode import AuthMode
from app.core.config import settings
from app.mission.principal_resolver import PrincipalResolutionError, resolve_principal
from app.mission.workflow_actor_types import WorkflowActor, WorkflowActorError
from app.models.mc_approval import McPrincipal


async def resolve_workflow_human(auth: AuthContext, session: AsyncSession) -> WorkflowActor:
    """Consume verified server AuthContext only, never a deserialized request body."""
    if settings.auth_mode != AuthMode.CLERK or (
        auth.user is not None and auth.user.clerk_user_id == LOCAL_AUTH_USER_ID
    ):
        raise WorkflowActorError("human_session_required")
    try:
        principal = await resolve_principal(auth, session)
    except PrincipalResolutionError as exc:
        raise WorkflowActorError(exc.code) from None
    current = await session.get(McPrincipal, principal.id, populate_existing=True)
    if current is None:
        raise WorkflowActorError("principal_not_registered")
    if not current.enabled:
        raise WorkflowActorError("principal_disabled")
    if (
        current.principal_type != "human"
        or current.trust_level != "trusted"
        or current.external_provider != "clerk"
        or auth.user is None
        or current.external_subject != auth.user.clerk_user_id
        or "human-owner" not in principal.role_slugs
    ):
        raise WorkflowActorError("principal_not_authorized")
    return WorkflowActor(
        actor_id=principal.id,
        actor_class="human",
        run_id=None,
        grant_id=None,
        mission_id=None,
        repo_id=None,
        card=None,
        worker_slug="human",
        role_slug="human-owner",
        allowed_record_types=frozenset({"human_approval"}),
        auth_provider="clerk",
    )

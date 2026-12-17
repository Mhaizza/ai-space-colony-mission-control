"""Claimed identity must match capability and trusted workflow context."""

import importlib
from dataclasses import replace
from uuid import UUID, uuid4

import pytest

from .test_workflow_attestation import comment, envelope_data, module


def setup(actor_class="worker"):
    types = importlib.import_module("app.mission.workflow_actor_types")
    api = importlib.import_module("app.mission.workflow_actor_authorization")
    data = envelope_data()
    data["payload"]["actor_class"] = actor_class
    run = UUID(data["payload"]["run_id"])
    worker, role, command = "cursor", "gameplay-engineer", "start_task"
    if actor_class == "reviewer":
        worker, role, command = "chatgpt-reviewer", "qa-reviewer", "review_result"
    if actor_class == "human":
        worker, role, command = "human", "human-owner", "human_approval"
        data["payload"]["run_id"] = None
        run = None
    data["payload"]["record"].update(worker=worker, role=role, type=command)
    if actor_class != "worker":
        data["payload"]["record"].update(
            artifact="path:self#docs/evidence.md", head="a" * 40, result="approved"
        )
    if actor_class == "human":
        data["payload"]["record"]["result"] = None
    actor = types.WorkflowActor(
        actor_id=UUID(data["payload"]["actor_id"]),
        actor_class=actor_class,
        run_id=run,
        grant_id=None if actor_class == "human" else uuid4(),
        mission_id=None if actor_class == "human" else uuid4(),
        repo_id=None if actor_class == "human" else 1291594730,
        card=None if actor_class == "human" else 163,
        worker_slug=worker,
        role_slug=role,
        allowed_record_types=frozenset({command}),
        auth_provider="clerk" if actor_class == "human" else "run_credential",
    )
    context = api.WorkflowCommandContext(
        mission_id=actor.mission_id or uuid4(),
        repo_id=1291594730,
        card=163,
        implementation_actor_id=uuid4(),
    )
    return api, actor, module().parse_signed_workflow_comment(comment(data)).payload, context


@pytest.mark.parametrize("kind", ["worker", "reviewer", "human"])
def test_allowed_command_returns_claims_without_approval(kind, monkeypatch):
    from app.mission import approval_service

    def forbidden(*args, **kwargs):
        pytest.fail("must not invoke approval service")

    for name in dir(approval_service):
        if not name.startswith("_") and callable(getattr(approval_service, name)):
            monkeypatch.setattr(approval_service, name, forbidden)
    api, actor, payload, context = setup(kind)
    result = api.authorize_workflow_command(actor, payload, context)
    assert result.actor is actor and result.payload is payload
    assert set(result.__slots__) == {"actor", "payload", "context"}
    with pytest.raises(AttributeError):
        result.context = context


@pytest.mark.parametrize(
    "field,value",
    [
        ("actor_id", uuid4()),
        ("run_id", uuid4()),
        ("mission_id", uuid4()),
        ("repo_id", 1),
        ("card", 164),
        ("actor_class", "human"),
    ],
)
def test_client_claims_cannot_replace_credential_scope(field, value):
    api, actor, payload, context = setup()
    actor = replace(actor, **{field: value})
    with pytest.raises(api.WorkflowActorError) as exc:
        api.authorize_workflow_command(actor, payload, context)
    assert exc.value.code == "scope_mismatch"


@pytest.mark.parametrize("field,value", [("repo_id", 1), ("card", 164)])
def test_human_is_bound_to_trusted_repo_card_context(field, value):
    api, actor, payload, context = setup("human")
    with pytest.raises(api.WorkflowActorError) as exc:
        api.authorize_workflow_command(actor, payload, replace(context, **{field: value}))
    assert exc.value.code == "scope_mismatch"


@pytest.mark.parametrize(
    "field,value",
    [
        ("worker_slug", "claude"),
        ("role_slug", "technical-director"),
        ("allowed_record_types", frozenset()),
        ("allowed_record_types", frozenset({"completion"})),
    ],
)
def test_credential_does_not_grant_other_commands(field, value):
    api, actor, payload, context = setup()
    with pytest.raises(api.WorkflowActorError) as exc:
        api.authorize_workflow_command(replace(actor, **{field: value}), payload, context)
    assert exc.value.code == "command_not_allowed"


@pytest.mark.parametrize(
    "missing,code", [(False, "self_review_forbidden"), (True, "review_context_required")]
)
def test_reviewer_must_be_separate_principal(missing, code):
    api, actor, payload, context = setup("reviewer")
    with pytest.raises(api.WorkflowActorError) as exc:
        api.authorize_workflow_command(
            actor,
            payload,
            replace(context, implementation_actor_id=None if missing else actor.actor_id),
        )
    assert exc.value.code == code


def test_ai_cannot_use_signed_human_claim():
    api, actor, _, context = setup()
    _, _, human_payload, _ = setup("human")
    with pytest.raises(api.WorkflowActorError) as exc:
        api.authorize_workflow_command(actor, human_payload, context)
    assert exc.value.code == "scope_mismatch"

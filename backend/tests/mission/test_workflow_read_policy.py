"""Historical authority remains independent of current bearer credentials."""

from dataclasses import replace
from datetime import timedelta
from importlib import import_module
from uuid import UUID

import pytest

from app.mission.workflow_attestation_keys import TrustedKeyRegistry
from tests.mission.test_workflow_attestation_keys import ISSUED, trusted


def api():
    return import_module("app.mission.workflow_read_policy")


def grant(**changes):
    data = dict(
        key_id="test-key",
        actor_id=UUID("00000000-0000-4000-8000-000000000003"),
        actor_class="worker",
        run_id=UUID("00000000-0000-4000-8000-000000000004"),
        mission_id=UUID(int=5),
        repo_id=1291594730,
        cards=frozenset({163}),
        worker_slug="cursor",
        role_slug="gameplay-engineer",
        allowed_record_types=frozenset({"start_task"}),
        valid_from=ISSUED - timedelta(days=1),
        valid_until=ISSUED + timedelta(days=1),
        revoked=False,
    )
    data.update(changes)
    return api().HistoricalActorGrant(**data)


def policy(*grants, **changes):
    data = dict(
        keys=TrustedKeyRegistry({"test-key": trusted()}),
        grants=grants,
        publisher_user_ids=frozenset({123}),
        enabled=True,
    )
    data.update(changes)
    return api().WorkflowReadPolicy(**data)


def test_policy_fingerprint_stable_and_sensitive():
    g = grant()
    p = policy(g)
    assert p.fingerprint == policy(g).fingerprint
    assert p.fingerprint != policy(replace(g, revoked=True)).fingerprint
    assert p.fingerprint != policy(g, enabled=False).fingerprint
    assert p.fingerprint != policy(g, publisher_user_ids=frozenset({124})).fingerprint
    with pytest.raises(TypeError):
        p.keys.snapshot()["evil"] = trusted()


@pytest.mark.parametrize(
    "changes",
    [
        {"repo_id": True},
        {"cards": frozenset({True})},
        {"valid_from": ISSUED.replace(tzinfo=None)},
        {"run_id": None},
        {"worker_slug": "human"},
        {"revoked": 1},
    ],
)
def test_invalid_grant_is_safe(changes):
    with pytest.raises(ValueError, match="invalid workflow read configuration"):
        grant(**changes)


def test_overlap_and_missing_key_rejected():
    with pytest.raises(ValueError):
        policy(grant(), grant())
    with pytest.raises(ValueError):
        policy(grant(key_id="missing"))


def test_historical_event_and_revocation():
    from app.mission.workflow_attestation_types import SignatureVerifiedEvent, WorkflowEventPayload
    from tests.mission.test_workflow_attestation import envelope_data

    event = SignatureVerifiedEvent(
        WorkflowEventPayload.model_validate(envelope_data()["payload"]), "test-key"
    )
    # Fixture uses the worker/role from the signed record, never from GitHub login.
    g = grant(worker_slug=event.payload.record["worker"], role_slug=event.payload.record["role"])
    assert api().authorize_historical_event(event, policy(g), mission_id=UUID(int=5)) == g
    for p, code in [
        (policy(), "untrusted_actor"),
        (policy(replace(g, revoked=True)), "revoked_actor"),
        (policy(g, enabled=False), "disabled_policy"),
    ]:
        with pytest.raises(api().WorkflowReadError) as exc:
            api().authorize_historical_event(event, p, mission_id=UUID(int=5))
        assert exc.value.code == code


@pytest.mark.parametrize(
    "changes",
    [
        {"run_id": UUID(int=10)},
        {"mission_id": UUID(int=10)},
        {"repo_id": 1},
        {"cards": frozenset({164})},
        {"worker_slug": "codex"},
        {"valid_until": ISSUED},
        {"valid_from": ISSUED + timedelta(seconds=1)},
    ],
)
def test_scope_and_exclusive_window(changes):
    from app.mission.workflow_attestation_types import SignatureVerifiedEvent, WorkflowEventPayload
    from tests.mission.test_workflow_attestation import envelope_data

    event = SignatureVerifiedEvent(
        WorkflowEventPayload.model_validate(envelope_data()["payload"]), "test-key"
    )
    with pytest.raises(api().WorkflowReadError) as exc:
        api().authorize_historical_event(event, policy(grant(**changes)), mission_id=UUID(int=5))
    assert exc.value.code == "actor_scope_mismatch"


def test_human_claim_needs_explicit_human_grant():
    from app.mission.workflow_attestation_types import SignatureVerifiedEvent, WorkflowEventPayload
    from tests.mission.test_workflow_attestation import envelope_data

    data = envelope_data()["payload"]
    data.update(actor_class="human", run_id=None, actor_id="00000000-0000-4000-8000-000000000006")
    data["record"].update(
        type="human_approval",
        worker="human",
        role="human-owner",
        artifact="pr:self#7",
        head="a" * 40,
    )
    event = SignatureVerifiedEvent(WorkflowEventPayload.model_validate(data), "test-key")
    with pytest.raises(api().WorkflowReadError) as exc:
        api().authorize_historical_event(event, policy(grant()), mission_id=UUID(int=5))
    assert exc.value.code == "untrusted_actor"
    human = grant(
        actor_id=UUID(data["actor_id"]),
        actor_class="human",
        run_id=None,
        worker_slug="human",
        role_slug="human-owner",
        allowed_record_types=frozenset({"human_approval"}),
    )
    assert api().authorize_historical_event(event, policy(human), mission_id=UUID(int=5)) == human

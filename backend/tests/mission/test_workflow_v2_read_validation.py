"""Batch replay, historical scope, actor separation and source binding."""

import base64
from dataclasses import replace
from datetime import timedelta
from importlib import import_module
from uuid import UUID

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.mission.workflow_attestation import canonical_payload_bytes, parse_signed_workflow_comment
from tests.mission.test_workflow_attestation import comment, envelope_data
from tests.mission.test_workflow_attestation_keys import ISSUED, SEED
from tests.mission.test_workflow_read_policy import grant, policy


def api():
    return import_module("app.mission.workflow_read_validation")


def observation(
    n=1,
    *,
    kind="worker",
    actor=3,
    operation=None,
    record_changes=None,
    signed_repo_id=1291594730,
    **changes,
):
    data = envelope_data()
    p = data["payload"]
    p["repo_id"] = signed_repo_id
    p["event_id"] = f"00000000-0000-4000-8000-{n:012d}"
    p["operation_id"] = f"00000000-0000-4000-8000-{operation or n:012d}"
    p["actor_id"] = f"00000000-0000-4000-8000-{actor:012d}"
    p["actor_class"] = kind
    if kind != "worker":
        p["record"].update(
            type="review_result" if kind == "reviewer" else "human_approval",
            worker="chatgpt-reviewer" if kind == "reviewer" else "human",
            role="qa-reviewer" if kind == "reviewer" else "human-owner",
            artifact="pr:self#7",
            head="a" * 40,
            result="approved" if kind == "reviewer" else None,
        )
    if kind == "human":
        p["run_id"] = None
    if record_changes:
        p["record"].update(record_changes)
    signature = Ed25519PrivateKey.from_private_bytes(SEED).sign(
        canonical_payload_bytes(parse_signed_workflow_comment(comment(data)).payload)
    )
    data["signature"] = base64.b64encode(signature).decode()
    source = dict(
        repo_id=1291594730,
        comment_id=n,
        publisher_user_id=123,
        issue_number=163,
        source_id=f"C{n}",
        body=comment(data),
        created_at=ISSUED + timedelta(seconds=n),
        updated_at=ISSUED + timedelta(seconds=n),
        authoritative=True,
    )
    source.update(changes)
    return api().WorkflowCommentObservation(**source)


def context(**changes):
    values = dict(
        mission_id=UUID(int=5),
        complete=True,
        artifact_repositories={"self": 1291594730, "mission-control": 99},
        pr_heads={(1291594730, 7): "a" * 40, (99, 7): "b" * 40},
    )
    values.update(changes)
    return api().WorkflowReadContext(**values)


def run(*sources, grants=None, **ctx):
    return api().evaluate_workflow_batch(
        tuple(sources), policy(*(grants or (grant(),))), context(**ctx)
    )


def reviewer(actor=6):
    return grant(
        actor_id=UUID(f"00000000-0000-4000-8000-{actor:012d}"),
        actor_class="reviewer",
        worker_slug="chatgpt-reviewer",
        role_slug="qa-reviewer",
        allowed_record_types=frozenset({"review_result"}),
    )


def test_valid_worker_and_idempotent_source():
    a = observation()
    result = run(a, a)
    assert len(result.accepted) == 1
    assert not result.findings


@pytest.mark.parametrize(
    "identity,code", [("event", "event_replay"), ("operation", "operation_replay")]
)
def test_duplicate_on_different_source_rejects_every_member(identity, code):
    a = observation()
    b = (
        replace(a, source_id="C2", comment_id=2)
        if identity == "event"
        else observation(2, operation=1)
    )
    for sources in [(a, b), (b, a)]:
        result = run(*sources)
        assert not result.accepted
        assert {f.code for f in result.findings} == {code}
        assert {f.source_id for f in result.findings} == {"C1", "C2"}


@pytest.mark.parametrize(
    "changes,code",
    [
        ({"publisher_user_id": 999}, "invalid_source"),
        ({"repo_id": 99}, "card_binding_mismatch"),
        ({"issue_number": 164}, "card_binding_mismatch"),
        ({"authoritative": False}, "card_binding_mismatch"),
        ({"updated_at": ISSUED + timedelta(seconds=5)}, "edited_comment"),
        (
            {
                "created_at": ISSUED + timedelta(seconds=301),
                "updated_at": ISSUED + timedelta(seconds=301),
            },
            "publication_time_mismatch",
        ),
    ],
)
def test_source_gate(changes, code):
    result = run(observation(**changes))
    assert not result.accepted
    assert result.findings[0].code == code


def test_partial_scope_never_accepts():
    result = run(observation(), complete=False)
    assert not result.accepted
    assert result.findings[0].code == "partial_scope"


def test_review_needs_distinct_actor_and_repo_qualified_head():
    a = observation()
    b = observation(2, kind="reviewer", actor=6)
    assert len(run(a, b, grants=(grant(), reviewer())).accepted) == 2
    assert run(b, grants=(reviewer(),)).findings[0].code == "review_context_required"
    wrong = run(a, b, grants=(grant(), reviewer()), pr_heads={(99, 7): "a" * 40})
    assert wrong.findings[0].code == "unresolvable_artifact"


def test_same_slug_different_actor_is_ambiguous():
    a, b = observation(), observation(2, actor=8)
    g = grant(actor_id=UUID("00000000-0000-4000-8000-000000000008"))
    result = run(a, b, grants=(grant(), g))
    assert not result.accepted
    assert {f.code for f in result.findings} == {"ambiguous_actor_assignment"}


def test_unsigned_uuid_does_not_poison_valid_event():
    a = observation()
    b = replace(a, source_id="bad", comment_id=2, body=a.body.replace('"card": 163', '"card": 164'))
    result = run(a, b)
    assert [c.source.source_id for c in result.accepted] == ["C1"]


def human():
    return grant(
        actor_id=UUID("00000000-0000-4000-8000-000000000009"),
        actor_class="human",
        run_id=None,
        worker_slug="human",
        role_slug="human-owner",
        allowed_record_types=frozenset({"human_approval"}),
    )


def test_human_requires_earlier_approved_review():
    a, b, c = (
        observation(),
        observation(2, kind="reviewer", actor=6),
        observation(3, kind="human", actor=9),
    )
    grants = (grant(), reviewer(), human())
    assert len(run(c, b, a, grants=grants).accepted) == 3
    assert run(a, c, grants=grants).findings[0].code == "approved_review_required"
    b = observation(2, kind="reviewer", actor=6, record_changes={"result": "revisions_required"})
    assert run(a, b, c, grants=grants).findings[0].code == "approved_review_required"


@pytest.mark.parametrize("seconds,accepted", [(-61, False), (-60, True), (300, True), (301, False)])
def test_publication_boundaries(seconds, accepted):
    source = observation(
        created_at=ISSUED + timedelta(seconds=seconds),
        updated_at=ISSUED + timedelta(seconds=seconds),
    )
    assert bool(run(source).accepted) == accepted


@pytest.mark.parametrize(
    "change,code",
    [
        ({"head": "b" * 40}, "stale_head"),
        ({"artifact": "path:self#src/main.ts"}, "unresolvable_artifact"),
        ({"supersedes": 99}, "invalid_supersession"),
    ],
)
def test_review_artifact_and_supersession(change, code):
    b = observation(2, kind="reviewer", actor=6, record_changes=change)
    assert run(observation(), b, grants=(grant(), reviewer())).findings[0].code == code


def test_self_review_denied():
    b = observation(2, kind="reviewer", actor=3)
    # Scope windows may not overlap for the same key/actor/run: distinct reviewer run.
    g = reviewer(actor=3)
    g = replace(g, run_id=UUID("00000000-0000-4000-8000-000000000010"))
    data = envelope_data()
    # Use a distinct signing actor run fixture below via re-signing the actual claim.
    import json

    data = json.loads(b.body.split("v2", 1)[1].split("-->", 1)[0])
    data["payload"]["run_id"] = str(g.run_id)
    data["signature"] = base64.b64encode(
        Ed25519PrivateKey.from_private_bytes(SEED).sign(
            canonical_payload_bytes(parse_signed_workflow_comment(comment(data)).payload)
        )
    ).decode()
    b = replace(b, body=comment(data))
    assert run(observation(), b, grants=(grant(), g)).findings[0].code == "self_review_forbidden"


def test_same_source_canonical_payload_whitespace_is_idempotent():
    import json

    a = observation()
    data = json.loads(a.body.split("v2", 1)[1].split("-->", 1)[0])
    b = replace(
        a, body="<!-- ai-workflow-record:v2 " + json.dumps(data, sort_keys=True, indent=2) + " -->"
    )
    assert len(run(a, b).accepted) == 1


def test_conflicting_body_on_same_source_rejects_every_observation():
    a = observation()
    b = replace(
        observation(2),
        comment_id=1,
        source_id="C1",
        created_at=a.created_at,
        updated_at=a.updated_at,
    )
    assert not run(a, b).accepted
    assert run(a, b).findings[0].code == "invalid_source"


def test_source_conflict_does_not_erase_signed_replay_identity():
    a = observation()
    b = replace(
        observation(2),
        comment_id=1,
        source_id="C1",
        created_at=a.created_at,
        updated_at=a.updated_at,
    )
    copied = replace(a, comment_id=3, source_id="C3")
    for sources in [(a, b, copied), (copied, b, a)]:
        result = run(*sources)
        assert not result.accepted
        assert ("C3", "event_replay") in {(f.source_id, f.code) for f in result.findings}

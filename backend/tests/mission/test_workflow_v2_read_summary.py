"""Projection evidence is bound to source, current policy and sync generation."""

from dataclasses import replace
from importlib import import_module
from uuid import UUID

import pytest

from tests.mission.test_workflow_read_policy import grant, policy
from tests.mission.test_workflow_v2_read_validation import observation, run


def payload(source):
    return dict(
        body=source.body,
        id=source.comment_id,
        _repo_id=source.repo_id,
        _source_id=source.source_id,
        _parent_number=source.issue_number,
        _authoritative=source.authoritative,
        user={"id": source.publisher_user_id},
        created_at=source.created_at.isoformat(),
        updated_at=source.updated_at.isoformat(),
    )


def annotated():
    api = import_module("app.mission.workflow_read_projection")
    source = observation()
    candidate = run(source).accepted[0]
    p = payload(source)
    p["_workflow_v2"] = api.build_v2_projection_annotation(
        candidate, policy_fingerprint=policy(grant()).fingerprint, generation_id=UUID(int=100)
    )
    return api, p


def test_current_annotation_accepts_and_body_mutation_invalidates():
    api, p = annotated()
    assert api.validate_v2_projection_annotation(
        p, policy=policy(grant()), scope_complete=True, generation_id=UUID(int=100)
    )
    p["body"] += " changed"
    assert not api.validate_v2_projection_annotation(
        p, policy=policy(grant()), scope_complete=True, generation_id=UUID(int=100)
    )


@pytest.mark.parametrize(
    "case", ["generation", "partial", "revoked", "disabled", "publisher", "repo"]
)
def test_stale_or_different_scope_never_accepts(case):
    api, p = annotated()
    current = policy(grant())
    if case == "revoked":
        current = policy(replace(grant(), revoked=True))
    if case == "disabled":
        current = policy(grant(), enabled=False)
    if case == "publisher":
        p["user"]["id"] = 999
    if case == "repo":
        p["_repo_id"] = 99
    assert not api.validate_v2_projection_annotation(
        p,
        policy=current,
        scope_complete=case != "partial",
        generation_id=UUID(int=101 if case == "generation" else 100),
    )


def test_annotation_claims_must_match_signed_source():
    api, p = annotated()
    p["_workflow_v2"]["event"]["record"]["card"] = 999
    assert not api.validate_v2_projection_annotation(
        p, policy=policy(grant()), scope_complete=True, generation_id=UUID(int=100)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("changed", [False, True, "policy"])
async def test_summary_generation_race_and_default_disabled(changed):
    from app.mission.read_service import get_workflow_summary
    from app.mission.types import SourceType
    from app.models.mc_projection import McProjectionRecord, McSyncState
    from tests.mission.test_read_service import SequentialSession

    _, p = annotated()
    row = McProjectionRecord(
        source_type=SourceType.GITHUB_ISSUE_COMMENT.value, source_id="C1", payload=p
    )
    state = dict(
        complete=True,
        generation_id=str(UUID(int=100)),
        policy_fingerprint=policy(grant()).fingerprint,
    )
    before = McSyncState(adapter_key="github", meta={"workflow_v2": state})
    after = McSyncState(
        adapter_key="github",
        meta={
            "workflow_v2": {
                **state,
                "generation_id": str(UUID(int=101 if changed is True else 100)),
                "policy_fingerprint": (
                    "different" if changed == "policy" else state["policy_fingerprint"]
                ),
            }
        },
    )
    session = SequentialSession([[before], [], [], [], [row], [after]])
    result = await get_workflow_summary(session, workflow_read_policy=policy(grant()))
    assert result.records[0].parsed_ok is (not changed)
    session = SequentialSession([[], [], [], [row]])
    result = await get_workflow_summary(session)
    assert not result.records[0].parsed_ok and result.records[0].card is None

"""Read-only adapter seam for explicit, disabled-by-default workflow policy."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.mission.types import QuarantineReason, SourceType
from app.mission.workflow_attestation import (
    parse_signed_workflow_comment,
    verify_signed_workflow_event,
)
from app.mission.workflow_attestation_types import AttestationError
from app.mission.workflow_read_policy import (
    WorkflowReadError,
    WorkflowReadPolicy,
    authorize_historical_event,
    positive_id,
)
from app.mission.workflow_read_projection import (
    build_v2_projection_annotation,
    observation_from_payload,
)
from app.mission.workflow_read_validation import WorkflowReadContext, evaluate_workflow_batch
from app.mission.workflow_record import (
    FULL_COMMIT_SHA,
    has_workflow_v2_marker,
    parse_artifact_ref,
)
from app.models.mc_projection import McProjectionRecord, McQuarantine

if TYPE_CHECKING:
    from app.mission.github_client import GitHubReadClient
    from app.mission.reconciliation import PartitionReconciler
    from app.mission.sync import SyncConfig, SyncResult


async def derive_v2_projection(
    session: AsyncSession,
    *,
    client: GitHubReadClient,
    config: SyncConfig,
    policy: WorkflowReadPolicy | None,
    mission_id: UUID | None,
    generation_id: UUID,
    reconciler: PartitionReconciler,
    result: SyncResult,
) -> dict[str, object]:
    rows = list(
        (
            await session.exec(
                select(McProjectionRecord).where(col(McProjectionRecord.tombstoned).is_(False))
            )
        ).all()
    )
    comments = [
        r
        for r in rows
        if r.source_type == SourceType.GITHUB_ISSUE_COMMENT.value
        and isinstance(r.payload.get("body"), str)
        and has_workflow_v2_marker(r.payload["body"])
    ]
    for row in comments:
        row.payload = {
            **row.payload,
            "_workflow_v2": {"status": "pending", "generation_id": str(generation_id)},
        }
    if not comments:
        return {
            "generation_id": str(generation_id),
            "complete": False,
            "policy_fingerprint": policy.fingerprint if policy else None,
        }
    findings: dict[str, str] = {}
    if policy is None or not policy.enabled or mission_id is None:
        findings = {r.source_id: "disabled_policy" for r in comments}
        complete = False
    else:
        required = frozenset(
            {
                SourceType.GITHUB_PROJECT_ITEM.value,
                SourceType.GITHUB_ISSUE.value,
                SourceType.GITHUB_PULL_REQUEST.value,
                SourceType.GITHUB_ISSUE_COMMENT.value,
            }
        )
        complete = reconciler.scope_complete(required)
        project_partition = f"project:{config.project_owner}:{config.project_number}"
        if not any(
            s.source_type == SourceType.GITHUB_PROJECT_ITEM.value
            and s.partition_key == project_partition
            for s in reconciler.reconcilable_partitions()
        ):
            complete = False
        names = {"self": (config.self_owner, config.self_repo)}
        if (
            config.mission_control_enabled
            and config.mission_control_owner
            and config.mission_control_repo
        ):
            names["mission-control"] = (config.mission_control_owner, config.mission_control_repo)
        repos: dict[str, int] = {}
        repo_names: dict[int, tuple[str, str]] = {}
        # One metadata read per configured repository per sync, never infer ID from claims.
        for qualifier, (owner, repo) in names.items():
            response = await client.rest_get(f"/repos/{owner}/{repo}")
            data = response.json_body
            if (
                response.status_code >= 400
                or not isinstance(data, dict)
                or not positive_id(data.get("id"))
            ):
                complete = False
                continue
            repos[qualifier] = data["id"]
            repo_names[data["id"]] = (owner, repo)
        linked: set[tuple[int, int, str]] = set()
        for row in rows:
            if row.source_type != SourceType.GITHUB_PROJECT_ITEM.value:
                continue
            content = row.payload.get("content")
            if not isinstance(content, dict) or content.get("__typename") != "Issue":
                continue
            repository = content.get("repository") or {}
            name_with_owner = repository.get("nameWithOwner")
            for repo_id, name in repo_names.items():
                if (
                    name_with_owner == "/".join(name)
                    and positive_id(content.get("number"))
                    and isinstance(content.get("id"), str)
                ):
                    linked.add((repo_id, content["number"], content["id"]))
        observations = []
        for row in comments:
            partition = row.partition_key
            source_repo_id = next(
                (
                    rid
                    for rid, (owner, repo) in repo_names.items()
                    if partition
                    == f"issue_comments:{owner}/{repo}#{row.payload.get('_parent_number')}"
                ),
                None,
            )
            payload = {
                **row.payload,
                "_repo_id": source_repo_id,
                "_source_id": row.source_id,
                "_authoritative": (
                    source_repo_id,
                    row.payload.get("_parent_number"),
                    row.payload.get("_parent_node_id"),
                )
                in linked,
            }
            row.payload = payload
            try:
                observations.append(observation_from_payload(payload))
            except WorkflowReadError as exc:
                findings[row.source_id] = exc.code
        heads: dict[tuple[int, int], str] = {}
        requested: set[tuple[int, int]] = set()
        for source in observations:
            try:
                event = verify_signed_workflow_event(
                    parse_signed_workflow_comment(source.body), policy.keys
                )
                authorize_historical_event(event, policy, mission_id=mission_id)
                artifact_value = event.payload.record["artifact"]
                artifact, _ = (
                    parse_artifact_ref(artifact_value)
                    if isinstance(artifact_value, str)
                    else (None, None)
                )
                if artifact and artifact.kind == "pr" and artifact.qualifier in repos:
                    requested.add((repos[artifact.qualifier], int(artifact.value)))
            except (WorkflowReadError, AttestationError):
                continue
        for repo_id, number in sorted(requested):
            owner, repo = repo_names[repo_id]
            response = await client.rest_get(f"/repos/{owner}/{repo}/pulls/{number}")
            data = response.json_body
            head = (data.get("head") or {}).get("sha") if isinstance(data, dict) else None
            if (
                response.status_code >= 400
                or not isinstance(head, str)
                or FULL_COMMIT_SHA.fullmatch(head) is None
            ):
                complete = False
                continue
            heads[(repo_id, number)] = head
        batch = evaluate_workflow_batch(
            tuple(observations), policy, WorkflowReadContext(mission_id, complete, repos, heads)
        )
        findings.update({f.source_id: f.code for f in batch.findings})
        # V1 assignment cannot resolve an actor UUID, nor silently choose between versions.
        for candidate in batch.accepted:
            if candidate.record.card in result.effective_assignments:
                findings[candidate.source.source_id] = "ambiguous_actor_assignment"
        mixed_cards = {c.record.card for c in batch.accepted if c.source.source_id in findings}
        card_repositories: dict[int, set[int]] = {}
        for candidate in batch.accepted:
            card_repositories.setdefault(candidate.record.card, set()).add(candidate.source.repo_id)
        mixed_cards.update(
            card for card, repos_for_card in card_repositories.items() if len(repos_for_card) > 1
        )
        for candidate in batch.accepted:
            if candidate.record.card in mixed_cards:
                findings[candidate.source.source_id] = "ambiguous_actor_assignment"
                continue
            row = next(r for r in comments if r.source_id == candidate.source.source_id)
            row.payload = {
                **row.payload,
                "_workflow_v2": build_v2_projection_annotation(
                    candidate, policy_fingerprint=policy.fingerprint, generation_id=generation_id
                ),
            }
            if candidate.record.type == "start_task":
                result.effective_assignments[candidate.record.card] = {
                    "worker": candidate.record.worker or "",
                    "role": candidate.record.role or "",
                    "comment_id": str(candidate.source.comment_id),
                    "record_type": candidate.record.type,
                    "actor_id": str(candidate.grant.actor_id),
                }
    for row in comments:
        code = findings.get(row.source_id)
        if code is None:
            continue
        row.payload = {
            **row.payload,
            "_workflow_v2": {
                "status": "pending" if code == "partial_scope" else "invalid",
                "generation_id": str(generation_id),
                "code": code,
            },
        }
        reason = QuarantineReason.WORKFLOW_V2_INVALID
        if code == "disabled_policy":
            reason = QuarantineReason.WORKFLOW_V2_DISABLED
        elif code == "partial_scope":
            reason = QuarantineReason.WORKFLOW_V2_PENDING
        elif code in {"event_replay", "operation_replay"}:
            reason = QuarantineReason.WORKFLOW_V2_REPLAY
        elif code in {"untrusted_actor", "revoked_actor", "unknown_key", "revoked_key"}:
            reason = QuarantineReason.WORKFLOW_V2_UNTRUSTED
        session.add(
            McQuarantine(
                source_type=row.source_type,
                source_id=row.source_id,
                source_url=row.source_url,
                source_updated_at=row.source_updated_at,
                reason_code=reason.value,
                message="Workflow v2 evidence rejected",
                diagnostic={"code": code},
            )
        )
        result.quarantined += 1
    return {
        "generation_id": str(generation_id),
        "complete": complete,
        "policy_fingerprint": policy.fingerprint if policy else None,
    }

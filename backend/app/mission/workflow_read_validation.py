"""Pure batch evaluator: signed identity, source, replay, and actor gates."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from uuid import UUID

from app.mission.workflow_attestation import (
    canonical_payload_bytes,
    parse_signed_workflow_comment,
    verify_signed_workflow_event,
)
from app.mission.workflow_attestation_types import AttestationError, SignatureVerifiedEvent
from app.mission.workflow_read_policy import (
    HistoricalActorGrant,
    WorkflowReadError,
    WorkflowReadPolicy,
    authorize_historical_event,
    positive_id,
    utc_time,
)
from app.mission.workflow_record import (
    FULL_COMMIT_SHA,
    ParsedWorkflowRecord,
    parse_workflow_record_payload,
)


@dataclass(frozen=True, slots=True)
class WorkflowCommentObservation:
    repo_id: int
    comment_id: int
    publisher_user_id: int
    issue_number: int
    source_id: str
    body: str
    created_at: datetime
    updated_at: datetime
    authoritative: bool

    def __post_init__(self) -> None:
        if (
            not all(
                positive_id(v)
                for v in (self.repo_id, self.comment_id, self.publisher_user_id, self.issue_number)
            )
            or not isinstance(self.source_id, str)
            or not self.source_id
            or not isinstance(self.body, str)
            or not utc_time(self.created_at)
            or not utc_time(self.updated_at)
            or type(self.authoritative) is not bool
        ):
            raise WorkflowReadError("invalid_source")


@dataclass(frozen=True, slots=True)
class WorkflowReadContext:
    mission_id: UUID
    complete: bool
    artifact_repositories: Mapping[str, int]
    pr_heads: Mapping[tuple[int, int], str]

    def __post_init__(self) -> None:
        repos = dict(self.artifact_repositories)
        heads = dict(self.pr_heads)
        if (
            not isinstance(self.mission_id, UUID)
            or type(self.complete) is not bool
            or any(
                k not in {"self", "mission-control"} or not positive_id(v) for k, v in repos.items()
            )
            or any(
                not isinstance(k, tuple)
                or len(k) != 2
                or not all(positive_id(v) for v in k)
                or not isinstance(sha, str)
                or FULL_COMMIT_SHA.fullmatch(sha) is None
                for k, sha in heads.items()
            )
        ):
            raise ValueError("invalid workflow read configuration")
        object.__setattr__(self, "artifact_repositories", MappingProxyType(repos))
        object.__setattr__(self, "pr_heads", MappingProxyType(heads))


@dataclass(frozen=True, slots=True)
class VerifiedWorkflowCandidate:
    source: WorkflowCommentObservation
    event: SignatureVerifiedEvent
    record: ParsedWorkflowRecord
    grant: HistoricalActorGrant


@dataclass(frozen=True, slots=True)
class WorkflowReadFinding:
    source_id: str
    code: str


@dataclass(frozen=True, slots=True)
class WorkflowBatchResult:
    accepted: tuple[VerifiedWorkflowCandidate, ...]
    findings: tuple[WorkflowReadFinding, ...]
    complete: bool
    policy_fingerprint: str


def evaluate_workflow_batch(
    observations: tuple[WorkflowCommentObservation, ...],
    policy: WorkflowReadPolicy,
    context: WorkflowReadContext,
) -> WorkflowBatchResult:
    findings: set[tuple[str, str]] = set()
    eligible: list[VerifiedWorkflowCandidate] = []
    for source in observations:
        try:
            if not policy.enabled:
                raise WorkflowReadError("disabled_policy")
            if not context.complete:
                raise WorkflowReadError("partial_scope")
            envelope = parse_signed_workflow_comment(source.body)
            event = verify_signed_workflow_event(envelope, policy.keys)
            grant = authorize_historical_event(event, policy, mission_id=context.mission_id)
            if source.publisher_user_id not in policy.publisher_user_ids:
                raise WorkflowReadError("invalid_source")
            if (
                not source.authoritative
                or source.repo_id != event.payload.repo_id
                or source.issue_number != event.payload.record["card"]
            ):
                raise WorkflowReadError("card_binding_mismatch")
            if source.created_at != source.updated_at:
                raise WorkflowReadError("edited_comment")
            issued = datetime.fromisoformat(event.payload.issued_at.replace("Z", "+00:00"))
            if not -60 <= (source.created_at - issued).total_seconds() <= 300:
                raise WorkflowReadError("publication_time_mismatch")
            parsed = parse_workflow_record_payload(json.dumps(dict(event.payload.record)))
            if parsed.record is None or not parsed.ok:
                raise WorkflowReadError("invalid_source")
            eligible.append(VerifiedWorkflowCandidate(source, event, parsed.record, grant))
        except (WorkflowReadError, AttestationError) as exc:
            findings.add((source.source_id, exc.code))

    rejected: set[str] = set()
    # Conflicting transport observations for one source cannot pick a winning body.
    source_groups: dict[tuple[int, int], list[VerifiedWorkflowCandidate]] = defaultdict(list)
    for c in eligible:
        source_groups[(c.source.repo_id, c.source.comment_id)].append(c)
    unique: list[VerifiedWorkflowCandidate] = []
    for group in source_groups.values():
        identities = {
            (
                c.source.repo_id,
                c.source.comment_id,
                c.source.source_id,
                c.source.publisher_user_id,
                c.source.issue_number,
                c.source.created_at,
                c.source.updated_at,
                c.source.authoritative,
                c.event.key_id,
                canonical_payload_bytes(c.event.payload),
            )
            for c in group
        }
        if len(identities) != 1:
            for c in group:
                rejected.add(c.source.source_id)
                findings.add((c.source.source_id, "invalid_source"))
        else:
            unique.append(min(group, key=lambda c: c.source.body))
    for attr, code in (("event_id", "event_replay"), ("operation_id", "operation_replay")):
        groups: dict[str, list[VerifiedWorkflowCandidate]] = defaultdict(list)
        for c in eligible:
            groups[getattr(c.event.payload, attr)].append(c)
        for group in groups.values():
            if len({(c.source.repo_id, c.source.comment_id) for c in group}) > 1:
                for c in group:
                    rejected.add(c.source.source_id)
                    # Event replay is the more specific diagnosis when both collide.
                    if (
                        code == "event_replay"
                        or (c.source.source_id, "event_replay") not in findings
                    ):
                        findings.add((c.source.source_id, code))
    viable = [c for c in unique if c.source.source_id not in rejected]
    actors: dict[tuple[int, int], set[UUID]] = defaultdict(set)
    for c in viable:
        if c.record.type == "start_task":
            actors[(c.source.repo_id, c.record.card)].add(c.grant.actor_id)
    accepted: list[VerifiedWorkflowCandidate] = []
    successors: dict[tuple[int, int], list[VerifiedWorkflowCandidate]] = defaultdict(list)
    for c in viable:
        if c.record.supersedes is not None:
            successors[(c.source.repo_id, c.record.supersedes)].append(c)
    duplicate_successors = {
        c.source.source_id for group in successors.values() if len(group) > 1 for c in group
    }
    for c in sorted(
        viable,
        key=lambda c: (
            c.source.created_at,
            c.source.comment_id,
            c.source.repo_id,
            c.source.source_id,
        ),
    ):
        try:
            effective = actors.get((c.source.repo_id, c.record.card), set())
            if len(effective) > 1:
                raise WorkflowReadError("ambiguous_actor_assignment")
            if c.record.type in {"review_result", "human_approval"}:
                artifact = c.record.artifact_parsed
                repo = context.artifact_repositories.get(artifact.qualifier) if artifact else None
                head = (
                    context.pr_heads.get((repo, int(artifact.value)))
                    if (artifact and artifact.kind == "pr" and repo is not None)
                    else None
                )
                if head is None:
                    raise WorkflowReadError("unresolvable_artifact")
                if c.record.head != head:
                    raise WorkflowReadError("stale_head")
                implementations = [
                    a
                    for a in accepted
                    if a.record.type == "start_task"
                    and a.source.repo_id == c.source.repo_id
                    and a.record.card == c.record.card
                ]
                if len(effective) != 1 or not implementations:
                    raise WorkflowReadError("review_context_required")
                if c.grant.actor_id in effective:
                    raise WorkflowReadError("self_review_forbidden")
                if c.record.type == "human_approval":
                    approval_issued = c.event.payload.issued_at
                    reviews = [
                        a
                        for a in accepted
                        if a.record.type == "review_result"
                        and a.record.result == "approved"
                        and a.record.card == c.record.card
                        and a.source.repo_id == c.source.repo_id
                        and a.record.artifact == c.record.artifact
                        and a.record.head == c.record.head
                        and a.event.payload.issued_at <= approval_issued
                        and (a.source.created_at, a.source.comment_id)
                        < (c.source.created_at, c.source.comment_id)
                        and a.grant.actor_id != c.grant.actor_id
                    ]
                    superseded = {
                        (a.source.repo_id, a.record.supersedes)
                        for a in accepted
                        if a.record.supersedes is not None
                    }
                    if not any(
                        (a.source.repo_id, a.source.comment_id) not in superseded for a in reviews
                    ):
                        raise WorkflowReadError("approved_review_required")
            if c.record.supersedes is not None:
                target = next(
                    (
                        a
                        for a in accepted
                        if a.source.repo_id == c.source.repo_id
                        and a.source.comment_id == c.record.supersedes
                    ),
                    None,
                )
                if (
                    target is None
                    or c.source.source_id in duplicate_successors
                    or target.record.card != c.record.card
                    or target.record.type != c.record.type
                    or target.record.artifact != c.record.artifact
                    or target.record.head != c.record.head
                    or target.grant.actor_id != c.grant.actor_id
                    or (target.source.created_at, target.source.comment_id)
                    >= (c.source.created_at, c.source.comment_id)
                ):
                    raise WorkflowReadError("invalid_supersession")
            accepted.append(c)
        except WorkflowReadError as exc:
            findings.add((c.source.source_id, exc.code))
    return WorkflowBatchResult(
        tuple(accepted),
        tuple(WorkflowReadFinding(*f) for f in sorted(findings)),
        context.complete,
        policy.fingerprint,
    )

"""Server-owned derived annotations; source claims alone are never evidence."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import datetime
from typing import cast
from uuid import UUID

from app.mission.workflow_attestation import (
    parse_signed_workflow_comment,
    verify_signed_workflow_event,
)
from app.mission.workflow_attestation_types import AttestationError
from app.mission.workflow_read_policy import WorkflowReadError, WorkflowReadPolicy
from app.mission.workflow_read_validation import (
    VerifiedWorkflowCandidate,
    WorkflowCommentObservation,
)


def observation_from_payload(payload: Mapping[str, object]) -> WorkflowCommentObservation:
    """Require original transport metadata; no fallback to now, login or URL."""
    try:
        user = payload["user"]
        if not isinstance(user, dict):
            raise ValueError
        created, updated = payload["created_at"], payload["updated_at"]
        if not isinstance(created, str) or not isinstance(updated, str):
            raise ValueError
        return WorkflowCommentObservation(
            repo_id=cast(int, payload["_repo_id"]),
            comment_id=cast(int, payload["id"]),
            publisher_user_id=user["id"],
            issue_number=cast(int, payload["_parent_number"]),
            source_id=cast(str, payload["_source_id"]),
            body=cast(str, payload["body"]),
            created_at=datetime.fromisoformat(created.replace("Z", "+00:00")),
            updated_at=datetime.fromisoformat(updated.replace("Z", "+00:00")),
            authoritative=cast(bool, payload["_authoritative"]),
        )
    except (KeyError, ValueError, TypeError):
        raise WorkflowReadError("invalid_source") from None


def source_digest(source: WorkflowCommentObservation) -> str:
    encoded = [
        source.repo_id,
        source.comment_id,
        source.publisher_user_id,
        source.issue_number,
        source.source_id,
        source.body,
        source.created_at.isoformat(),
        source.updated_at.isoformat(),
        source.authoritative,
    ]
    return hashlib.sha256(
        json.dumps(encoded, ensure_ascii=True, separators=(",", ":")).encode()
    ).hexdigest()


def build_v2_projection_annotation(
    candidate: VerifiedWorkflowCandidate, *, policy_fingerprint: str, generation_id: UUID
) -> dict[str, object]:
    return dict(
        status="accepted",
        policy_fingerprint=policy_fingerprint,
        generation_id=str(generation_id),
        source_digest=source_digest(candidate.source),
        event=candidate.event.payload.model_dump(mode="json"),
        key_id=candidate.event.key_id,
    )


def validate_v2_projection_annotation(
    payload: Mapping[str, object],
    *,
    policy: WorkflowReadPolicy,
    scope_complete: bool,
    generation_id: UUID,
) -> bool:
    annotation = payload.get("_workflow_v2")
    if not policy.enabled or not scope_complete or not isinstance(annotation, dict):
        return False
    if (
        annotation.get("status") != "accepted"
        or annotation.get("generation_id") != str(generation_id)
        or annotation.get("policy_fingerprint") != policy.fingerprint
    ):
        return False
    try:
        source = observation_from_payload(payload)
        event = verify_signed_workflow_event(
            parse_signed_workflow_comment(source.body), policy.keys
        )
        if (
            annotation.get("event") != event.payload.model_dump(mode="json")
            or annotation.get("key_id") != event.key_id
        ):
            return False
    except (WorkflowReadError, AttestationError):
        return False
    return annotation.get("source_digest") == source_digest(source)

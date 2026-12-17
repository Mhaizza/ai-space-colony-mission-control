"""Explicit historical issuer authority, independent of current credentials."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from app.mission.workflow_actor_types import WorkflowActorError, validate_ai_scope
from app.mission.workflow_attestation_keys import TrustedKeyRegistry
from app.mission.workflow_attestation_types import KEY_ID_PATTERN, SignatureVerifiedEvent

ReadErrorCode = Literal[
    "disabled_policy",
    "untrusted_actor",
    "revoked_actor",
    "actor_scope_mismatch",
    "publication_time_mismatch",
    "invalid_source",
    "edited_comment",
    "card_binding_mismatch",
    "unresolvable_artifact",
    "stale_head",
    "event_replay",
    "operation_replay",
    "partial_scope",
    "ambiguous_actor_assignment",
    "review_context_required",
    "self_review_forbidden",
    "approved_review_required",
    "invalid_supersession",
]


class WorkflowReadError(Exception):
    """Closed diagnostic codes; no source text or credentials."""

    def __init__(self, code: ReadErrorCode) -> None:
        self.code = code
        super().__init__(code)


def positive_id(value: object) -> bool:
    return type(value) is int and value > 0


def utc_time(value: object) -> bool:
    return isinstance(value, datetime) and value.utcoffset() == timedelta(0)


@dataclass(frozen=True, slots=True)
class HistoricalActorGrant:
    key_id: str
    actor_id: UUID
    actor_class: Literal["worker", "reviewer", "human"]
    run_id: UUID | None
    mission_id: UUID
    repo_id: int
    cards: frozenset[int]
    worker_slug: str
    role_slug: str
    allowed_record_types: frozenset[str]
    valid_from: datetime
    valid_until: datetime
    revoked: bool

    def __post_init__(self) -> None:
        try:
            valid = (
                isinstance(self.key_id, str)
                and KEY_ID_PATTERN.fullmatch(self.key_id) is not None
                and isinstance(self.actor_id, UUID)
                and isinstance(self.mission_id, UUID)
                and positive_id(self.repo_id)
                and bool(self.cards)
                and all(positive_id(c) for c in self.cards)
                and utc_time(self.valid_from)
                and utc_time(self.valid_until)
                and self.valid_from < self.valid_until
                and type(self.revoked) is bool
            )
            commands = frozenset(self.allowed_record_types)
            if self.actor_class == "human":
                valid = valid and self.run_id is None and self.worker_slug == "human"
                valid = valid and self.role_slug == "human-owner"
                valid = valid and commands == frozenset({"human_approval"})
            else:
                valid = valid and isinstance(self.run_id, UUID)
                validate_ai_scope(self.actor_class, self.worker_slug, self.role_slug, commands)
            if not valid:
                raise ValueError
            object.__setattr__(self, "cards", frozenset(self.cards))
            object.__setattr__(self, "allowed_record_types", commands)
        except (ValueError, TypeError, WorkflowActorError):
            raise ValueError("invalid workflow read configuration") from None


@dataclass(frozen=True, slots=True)
class WorkflowReadPolicy:
    keys: TrustedKeyRegistry
    grants: tuple[HistoricalActorGrant, ...]
    publisher_user_ids: frozenset[int]
    enabled: bool = False
    fingerprint: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.keys, TrustedKeyRegistry) or type(self.enabled) is not bool:
            raise ValueError("invalid workflow read configuration")
        grants = tuple(self.grants)
        publishers = frozenset(self.publisher_user_ids)
        if not all(positive_id(p) for p in publishers):
            raise ValueError("invalid workflow read configuration")
        for index, g in enumerate(grants):
            if not isinstance(g, HistoricalActorGrant) or self.keys.get(g.key_id) is None:
                raise ValueError("invalid workflow read configuration")
            for other in grants[:index]:
                if (
                    (g.key_id, g.actor_id, g.run_id, g.mission_id, g.repo_id)
                    == (other.key_id, other.actor_id, other.run_id, other.mission_id, other.repo_id)
                    and g.cards & other.cards
                    and max(g.valid_from, other.valid_from) < min(g.valid_until, other.valid_until)
                ):
                    raise ValueError("invalid workflow read configuration")
        object.__setattr__(self, "grants", grants)
        object.__setattr__(self, "publisher_user_ids", publishers)
        entries = [
            dict(
                key_id=g.key_id,
                actor_id=str(g.actor_id),
                actor_class=g.actor_class,
                run_id=str(g.run_id) if g.run_id else None,
                mission_id=str(g.mission_id),
                repo_id=g.repo_id,
                cards=sorted(g.cards),
                worker=g.worker_slug,
                role=g.role_slug,
                commands=sorted(g.allowed_record_types),
                valid_from=g.valid_from.isoformat(),
                valid_until=g.valid_until.isoformat(),
                revoked=g.revoked,
            )
            for g in grants
        ]
        encoded = dict(
            enabled=self.enabled,
            publishers=sorted(publishers),
            grants=sorted(entries, key=lambda e: json.dumps(e, sort_keys=True)),
            keys=[
                dict(
                    key_id=k.key_id,
                    public_key=k.public_key.hex(),
                    valid_from=k.valid_from.isoformat(),
                    valid_until=k.valid_until.isoformat(),
                    revoked=k.revoked,
                )
                for _, k in sorted(self.keys.snapshot().items())
            ],
        )
        object.__setattr__(
            self,
            "fingerprint",
            hashlib.sha256(
                json.dumps(encoded, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest(),
        )


def authorize_historical_event(
    event: SignatureVerifiedEvent, policy: WorkflowReadPolicy, *, mission_id: UUID
) -> HistoricalActorGrant:
    if not policy.enabled:
        raise WorkflowReadError("disabled_policy")
    if not isinstance(event, SignatureVerifiedEvent):
        raise WorkflowReadError("untrusted_actor")
    p = event.payload
    issued = datetime.fromisoformat(p.issued_at.replace("Z", "+00:00"))
    actors = [
        g for g in policy.grants if g.key_id == event.key_id and str(g.actor_id) == p.actor_id
    ]
    if not actors:
        raise WorkflowReadError("untrusted_actor")
    for g in actors:
        if (
            g.actor_class == p.actor_class
            and (str(g.run_id) if g.run_id else None) == p.run_id
            and g.mission_id == mission_id
            and g.repo_id == p.repo_id
            and p.record["card"] in g.cards
            and g.worker_slug == p.record["worker"]
            and g.role_slug == p.record["role"]
            and p.record["type"] in g.allowed_record_types
            and g.valid_from <= issued < g.valid_until
        ):
            key = policy.keys.get(event.key_id)
            if g.revoked or key is None or key.revoked:
                raise WorkflowReadError("revoked_actor")
            if not key.valid_from <= issued < key.valid_until:
                raise WorkflowReadError("actor_scope_mismatch")
            if p.actor_class == "worker" and p.record["supersedes"] is not None:
                raise WorkflowReadError("invalid_supersession")
            return g
    raise WorkflowReadError("actor_scope_mismatch")

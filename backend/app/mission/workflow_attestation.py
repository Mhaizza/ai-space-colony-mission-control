"""Pure v2 parsing and signing profile, deliberately disconnected from runtime."""

from __future__ import annotations

import base64
import json
import re
from datetime import UTC, datetime

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import ValidationError

from app.mission.workflow_attestation_keys import TrustedKeyRegistry
from app.mission.workflow_attestation_types import (
    AttestationError,
    SignatureVerifiedEvent,
    SignedWorkflowEnvelope,
    WorkflowEventPayload,
)

_MAX_COMMENT_BYTES = 16_384
_OPENER = re.compile(r"<!--\s*ai-workflow-record:v([0-9]+)\b")
_MARKER = re.compile(r"<!--\s*ai-workflow-record:v2\b([\s\S]*?)-->")


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Compare decoded JSON names, including Unicode-escaped spellings."""
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise AttestationError("duplicate_key")
        result[key] = value
    return result


def parse_signed_workflow_comment(comment: str) -> SignedWorkflowEnvelope:
    """Require exactly one complete v2 marker; reject ambiguous or unsafe JSON."""
    try:
        size = len(comment.encode("utf-8"))
    except UnicodeEncodeError:
        raise AttestationError("invalid_schema") from None
    if size > _MAX_COMMENT_BYTES:
        raise AttestationError("payload_too_large")
    openers = list(_OPENER.finditer(comment))
    markers = list(_MARKER.finditer(comment))
    if len(openers) != 1 or openers[0].group(1) != "2" or len(markers) != 1:
        raise AttestationError("invalid_marker")
    payload_text = markers[0].group(1).strip()
    try:
        data = json.loads(payload_text, object_pairs_hook=_unique_object)
        return SignedWorkflowEnvelope.model_validate(data)
    except (ValueError, RecursionError, ValidationError):
        raise AttestationError("invalid_schema") from None


def canonical_payload_bytes(payload: WorkflowEventPayload) -> bytes:
    """The v2 signing profile, including nulls; not an RFC 8785 implementation."""
    return json.dumps(
        payload.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")


def verify_signed_workflow_event(
    envelope: SignedWorkflowEnvelope, registry: TrustedKeyRegistry
) -> SignatureVerifiedEvent:
    """Verify signed claims only; authorization and replay policy are separate gates."""
    key = registry.get(envelope.key_id)
    if key is None:
        raise AttestationError("unknown_key")
    if key.revoked:
        raise AttestationError("revoked_key")
    issued_at = datetime.strptime(envelope.payload.issued_at, "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=UTC
    )
    if not key.valid_from <= issued_at < key.valid_until:
        raise AttestationError("key_outside_validity")
    try:
        Ed25519PublicKey.from_public_bytes(key.public_key).verify(
            base64.b64decode(envelope.signature, validate=True),
            canonical_payload_bytes(envelope.payload),
        )
    except InvalidSignature:
        raise AttestationError("invalid_signature") from None
    return SignatureVerifiedEvent(payload=envelope.payload, key_id=envelope.key_id)

"""Immutable, closed signed-record types; claims do not grant actor authority."""

from __future__ import annotations

import base64
import binascii
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import Literal, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

from app.mission.workflow_record import parse_workflow_record_payload

KEY_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}", re.ASCII)
_UTC_TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
RecordValue = str | int | None


class AttestationError(Exception):
    """Safe public error: never includes source payload or credential material."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class WorkflowEventPayload(BaseModel):
    """Signed claims only; the caller must separately check actor authorization."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    version: Literal[2]
    event_id: str
    operation_id: str
    actor_id: str
    run_id: str | None
    actor_class: Literal["worker", "reviewer", "human"]
    repo_id: int = Field(gt=0)
    issued_at: str
    record: Mapping[str, RecordValue]

    @field_validator("version", mode="before")
    @classmethod
    def _integer_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("version must be an integer")
        return value

    @field_validator("event_id", "operation_id", "actor_id", "run_id")
    @classmethod
    def _canonical_uuid(cls, value: str | None) -> str | None:
        if value is not None and str(UUID(value)) != value:
            raise ValueError("UUID must be canonical lowercase")
        return value

    @field_validator("issued_at")
    @classmethod
    def _issued_at_utc(cls, value: str) -> str:
        if _UTC_TIMESTAMP.fullmatch(value) is None:
            raise ValueError("issued_at must use UTC seconds")
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
        return value

    @field_validator("record", mode="before")
    @classmethod
    def _v1_record(cls, value: object) -> object:
        if not isinstance(value, dict) or any(
            not isinstance(key, str) or type(item) not in {str, int, type(None)}
            for key, item in value.items()
        ):
            raise ValueError("record must contain scalar fields")
        if not parse_workflow_record_payload(json.dumps(value, allow_nan=False)).ok:
            raise ValueError("record violates the v1 payload contract")
        return value

    @field_validator("record")
    @classmethod
    def _freeze_record(cls, value: Mapping[str, RecordValue]) -> Mapping[str, RecordValue]:
        return MappingProxyType(dict(value))

    @field_serializer("record")
    def _serialize_record(self, value: Mapping[str, RecordValue]) -> dict[str, RecordValue]:
        return dict(value)

    @model_validator(mode="after")
    def _run_binding(self) -> Self:
        if (self.actor_class == "human") != (self.run_id is None):
            raise ValueError("human requires null run_id; worker/reviewer require a run UUID")
        return self


class SignedWorkflowEnvelope(BaseModel):
    """Only a payload, registry key ID, and canonical Ed25519 signature."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    payload: WorkflowEventPayload
    key_id: str
    signature: str

    @field_validator("key_id")
    @classmethod
    def _key_id(cls, value: str) -> str:
        if KEY_ID_PATTERN.fullmatch(value) is None:
            raise ValueError("invalid key ID")
        return value

    @field_validator("signature")
    @classmethod
    def _canonical_signature(cls, value: str) -> str:
        try:
            raw = base64.b64decode(value, validate=True)
        except (ValueError, binascii.Error):
            raise ValueError("invalid signature encoding") from None
        if len(raw) != 64 or base64.b64encode(raw).decode("ascii") != value:
            raise ValueError("invalid signature encoding")
        return value


@dataclass(frozen=True, slots=True)
class SignatureVerifiedEvent:
    """Signature validity only. No decision or actor capability is implied."""

    payload: WorkflowEventPayload
    key_id: str

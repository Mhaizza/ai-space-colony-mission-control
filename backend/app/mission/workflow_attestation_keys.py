"""Operator-provided immutable public keys; no keys are accepted from comments."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from types import MappingProxyType

from app.mission.workflow_attestation_types import KEY_ID_PATTERN


@dataclass(frozen=True, slots=True)
class TrustedSigningKey:
    """A public key and its UTC validity window; revocation applies to all events."""

    key_id: str
    public_key: bytes
    valid_from: datetime
    valid_until: datetime
    revoked: bool

    def __post_init__(self) -> None:
        if not isinstance(self.key_id, str) or KEY_ID_PATTERN.fullmatch(self.key_id) is None:
            raise ValueError("invalid trusted key configuration")
        if type(self.public_key) is not bytes or len(self.public_key) != 32:
            raise ValueError("invalid trusted key configuration")
        for value in (self.valid_from, self.valid_until):
            if not isinstance(value, datetime) or value.utcoffset() != timedelta(0):
                raise ValueError("invalid trusted key configuration")
        if self.valid_from >= self.valid_until or type(self.revoked) is not bool:
            raise ValueError("invalid trusted key configuration")


@dataclass(frozen=True, slots=True, init=False)
class TrustedKeyRegistry:
    """Snapshot of trusted keys, rejecting public-key aliases including revoked keys."""

    _keys: Mapping[str, TrustedSigningKey]

    def __init__(self, keys: Mapping[str, TrustedSigningKey]) -> None:
        snapshot = dict(keys)
        seen: set[bytes] = set()
        for key_id, entry in snapshot.items():
            if not isinstance(entry, TrustedSigningKey) or key_id != entry.key_id:
                raise ValueError("invalid trusted key configuration")
            if entry.public_key in seen:
                raise ValueError("invalid trusted key configuration")
            seen.add(entry.public_key)
        object.__setattr__(self, "_keys", MappingProxyType(snapshot))

    def get(self, key_id: str) -> TrustedSigningKey | None:
        """Look up the configured key without revealing mutable registry state."""
        return self._keys.get(key_id)

    def snapshot(self) -> Mapping[str, TrustedSigningKey]:
        """Immutable configuration snapshot for historical policy fingerprints."""
        return self._keys

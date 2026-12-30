"""Server-only principal registry schema for workflow-record authorization (54-A).

Validated custody metadata is not proof of custody or author-time authority.
No admission, source-actor matching, or gate-effectiveness semantics are changed here.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Final, Literal, cast

from app.mission.role_slugs import ROLE_SLUGS
from app.mission.types import ASSIGNMENT_WORKER_IDS, TrustClass

WorkerIdentity = Literal["codex", "claude", "cursor", "openclaw"]

_MAX_BYTES: Final = 64 * 1024
_MAX_ENTRIES: Final = 256
_MAX_OPAQUE: Final = 256
_LOGIN_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*", re.ASCII)
_OPAQUE_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*", re.ASCII)
_TOKEN_PREFIXES: Final = ("ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_")
_UTC_INSTANT = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}" r"(?:\.[0-9]{1,6})?(?:Z|\+00:00)",
    re.ASCII,
)
_BASE_FIELDS: Final = frozenset(
    {"github_login", "github_actor_id", "trust_class", "custody_attestation"}
)
_WORKER_FIELDS: Final = frozenset({"worker_identity", "allowed_roles", "declarable_identities"})
_CUSTODY_FIELDS: Final = frozenset(
    {
        "attestation_reference",
        "attested_at",
        "attested_by",
        "credential_epoch",
        "credential_class",
        "isolated",
    }
)


class RegistryValidationError(ValueError):
    """A stable, input-free error from the registry schema parser."""

    def __init__(self, category: str) -> None:
        super().__init__(f"MC_PRINCIPAL_REGISTRY_JSON: {category}")
        self.category = category


@dataclass(frozen=True, slots=True)
class CustodyAttestation:
    """Owner-supplied nonsecret metadata, not a verified credential or proof."""

    attestation_reference: str
    attested_at: datetime
    attested_by: str
    credential_epoch: str
    credential_class: TrustClass
    isolated: Literal[True] = True


@dataclass(frozen=True, slots=True)
class PrincipalEntry:
    """One GitHub-login principal mapped to a trust class."""

    github_login: str
    trust_class: TrustClass
    github_actor_id: int
    custody_attestation: CustodyAttestation
    worker_identity: WorkerIdentity | None = None
    allowed_roles: frozenset[str] = frozenset()
    declarable_identities: frozenset[WorkerIdentity] = frozenset()


@dataclass(frozen=True, slots=True)
class PrincipalRegistry:
    """Immutable, closed login -> trust-class map."""

    entries_by_login: Mapping[str, PrincipalEntry]

    def __post_init__(self) -> None:
        object.__setattr__(self, "entries_by_login", MappingProxyType(dict(self.entries_by_login)))

    def __deepcopy__(self, _memo: dict[int, object]) -> PrincipalRegistry:
        # Every value and the copied mapping are immutable.
        return self

    def get(self, github_login: str) -> PrincipalEntry | None:
        return self.entries_by_login.get(github_login.lower())

    def workers(self) -> list[PrincipalEntry]:
        return [e for e in self.entries_by_login.values() if e.trust_class == "worker"]

    def humans(self) -> list[PrincipalEntry]:
        return [e for e in self.entries_by_login.values() if e.trust_class == "human"]

    def reviewers(self) -> list[PrincipalEntry]:
        return [e for e in self.entries_by_login.values() if e.trust_class == "reviewer"]

    def registered_worker_identities(self) -> frozenset[str]:
        return frozenset(e.worker_identity for e in self.workers() if e.worker_identity is not None)


_EMPTY: Final[PrincipalRegistry] = PrincipalRegistry(entries_by_login={})


def empty_principal_registry() -> PrincipalRegistry:
    """Return an empty registry (adapter inactive / tests)."""
    return _EMPTY


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise RegistryValidationError("duplicate_json_key")
        result[key] = value
    return result


def _reject_constant(_value: str) -> None:
    raise RegistryValidationError("invalid_json")


def parse_principal_registry_json(
    raw: object, *, require_explicit: bool = False
) -> PrincipalRegistry:
    """Parse version 1 only; blank is allowed only for the inactive adapter.

    The parser never interpolates input into an exception. No owner metadata is
    minted, no legacy object is auto-upgraded, and no source actor is inferred.
    """
    if not isinstance(raw, str):
        raise RegistryValidationError("input_type")
    try:
        size = len(raw.encode("utf-8", errors="strict"))
    except UnicodeError:
        raise RegistryValidationError("invalid_utf8") from None
    if size > _MAX_BYTES:
        raise RegistryValidationError("input_size")
    if not raw.strip():
        if require_explicit:
            raise RegistryValidationError("explicit_registry_required")
        return _EMPTY
    try:
        payload = json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except RegistryValidationError:
        raise
    except (ValueError, RecursionError):
        raise RegistryValidationError("invalid_json") from None

    if not isinstance(payload, dict) or set(payload) != {"schema_version", "principals"}:
        raise RegistryValidationError("envelope_fields")
    version = payload["schema_version"]
    if type(version) is not int or version != 1:
        raise RegistryValidationError("schema_version")
    principals = payload["principals"]
    if not isinstance(principals, list):
        raise RegistryValidationError("principals_type")
    if len(principals) > _MAX_ENTRIES:
        raise RegistryValidationError("principals_limit")

    entries: dict[str, PrincipalEntry] = {}
    actors: set[int] = set()
    references: set[str] = set()
    epochs: set[str] = set()
    for item in principals:
        entry = _parse_entry(item)
        if entry.github_login in entries:
            raise RegistryValidationError("duplicate_login")
        if entry.github_actor_id in actors:
            raise RegistryValidationError("duplicate_actor")
        custody = entry.custody_attestation
        if custody.attestation_reference in references:
            raise RegistryValidationError("duplicate_attestation_reference")
        if custody.credential_epoch in epochs:
            raise RegistryValidationError("duplicate_credential_epoch")
        entries[entry.github_login] = entry
        actors.add(entry.github_actor_id)
        references.add(custody.attestation_reference)
        epochs.add(custody.credential_epoch)
    return PrincipalRegistry(entries_by_login=entries)


def _login(value: object, *, allow_bot: bool, category: str) -> str:
    if not isinstance(value, str) or not value.isascii():
        raise RegistryValidationError(category)
    normalized = value.lower()
    bot = normalized.endswith("[bot]")
    base = normalized[:-5] if bot else normalized
    if (bot and not allow_bot) or len(base) > 39 or not _LOGIN_PATTERN.fullmatch(base):
        raise RegistryValidationError(category)
    return normalized


def _opaque(value: object, *, category: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) > _MAX_OPAQUE
        or not _OPAQUE_PATTERN.fullmatch(value)
        or ".." in value
        or value.lower().startswith(_TOKEN_PREFIXES)
    ):
        raise RegistryValidationError(category)
    return value


def _instant(value: object) -> datetime:
    if not isinstance(value, str) or not _UTC_INSTANT.fullmatch(value):
        raise RegistryValidationError("attested_at")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise RegistryValidationError("attested_at") from None
    if parsed > datetime.now(UTC):
        raise RegistryValidationError("attested_at")
    return parsed


def _parse_attestation(item: object, trust: TrustClass) -> CustodyAttestation:
    if not isinstance(item, dict) or set(item) != _CUSTODY_FIELDS:
        raise RegistryValidationError("custody_attestation_fields")
    if item["isolated"] is not True:
        raise RegistryValidationError("isolated")
    if item["credential_class"] != trust:
        raise RegistryValidationError("credential_class")
    return CustodyAttestation(
        attestation_reference=_opaque(
            item["attestation_reference"], category="attestation_reference"
        ),
        attested_at=_instant(item["attested_at"]),
        # An external Human owner need not be enrolled in this runtime registry.
        # Format validation only; provenance belongs to the separately reviewed boundary.
        attested_by=_login(item["attested_by"], allow_bot=False, category="attested_by"),
        credential_epoch=_opaque(item["credential_epoch"], category="credential_epoch"),
        credential_class=trust,
    )


def _closed_list(value: object, allowed: frozenset[str], *, category: str) -> frozenset[str]:
    if not isinstance(value, list) or len(value) > len(allowed):
        raise RegistryValidationError(category)
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str) or item not in allowed or item in seen:
            raise RegistryValidationError(category)
        seen.add(item)
    return frozenset(seen)


def _parse_entry(item: object) -> PrincipalEntry:
    if not isinstance(item, dict):
        raise RegistryValidationError("principal_type")
    trust_value = item.get("trust_class")
    if not isinstance(trust_value, str) or trust_value not in {"worker", "human", "reviewer"}:
        raise RegistryValidationError("trust_class")
    trust = cast(TrustClass, trust_value)
    expected = _BASE_FIELDS | _WORKER_FIELDS if trust == "worker" else _BASE_FIELDS
    if set(item) != expected:
        raise RegistryValidationError("principal_fields")

    login = _login(item["github_login"], allow_bot=trust != "human", category="github_login")
    actor = item["github_actor_id"]
    if type(actor) is not int or actor <= 0:
        raise RegistryValidationError("github_actor_id")
    custody = _parse_attestation(item["custody_attestation"], trust)
    if trust != "worker":
        return PrincipalEntry(login, trust, actor, custody)

    identity = item["worker_identity"]
    if not isinstance(identity, str) or identity not in ASSIGNMENT_WORKER_IDS:
        raise RegistryValidationError("worker_identity")
    roles = _closed_list(
        item["allowed_roles"], ROLE_SLUGS - {"qa-reviewer", "human-owner"}, category="allowed_roles"
    )
    declarable = _closed_list(
        item["declarable_identities"], ASSIGNMENT_WORKER_IDS, category="declarable_identities"
    )
    return PrincipalEntry(
        github_login=login,
        trust_class=trust,
        github_actor_id=actor,
        custody_attestation=custody,
        worker_identity=cast(WorkerIdentity, identity),
        allowed_roles=roles,
        declarable_identities=cast(frozenset[WorkerIdentity], declarable),
    )

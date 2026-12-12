"""Ed25519 trust lifecycle; the published RFC seed is test-only material."""

from __future__ import annotations

import base64
import importlib
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .test_workflow_attestation import comment, envelope_data, module

SEED = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
PUBLIC = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
ISSUED = datetime(2026, 9, 26, 10, tzinfo=UTC)


def keys():
    return importlib.import_module("app.mission.workflow_attestation_keys")


def trusted(**overrides):
    values = dict(
        key_id="test-key",
        public_key=PUBLIC,
        valid_from=ISSUED,
        valid_until=ISSUED + timedelta(days=1),
        revoked=False,
    )
    values.update(overrides)
    return keys().TrustedSigningKey(**values)


def signed(*, human=False):
    api = module()
    data = envelope_data()
    if human:
        data["payload"]["actor_class"] = "human"
        data["payload"]["run_id"] = None
    parsed = api.parse_signed_workflow_comment(comment(data))
    raw = Ed25519PrivateKey.from_private_bytes(SEED).sign(
        api.canonical_payload_bytes(parsed.payload)
    )
    data["signature"] = base64.b64encode(raw).decode("ascii")
    return api.parse_signed_workflow_comment(comment(data))


def test_valid_signature_returns_original_claims_only():
    envelope = signed()
    result = module().verify_signed_workflow_event(
        envelope, keys().TrustedKeyRegistry({"test-key": trusted()})
    )
    assert result.payload is envelope.payload
    assert result.key_id == "test-key"


@pytest.mark.parametrize(
    "case,code",
    [
        ("unknown", "unknown_key"),
        ("revoked", "revoked_key"),
        ("before", "key_outside_validity"),
        ("end", "key_outside_validity"),
    ],
)
def test_untrusted_or_outside_window_fails_closed(case, code):
    changes = {
        "revoked": {"revoked": True},
        "before": {"valid_from": ISSUED + timedelta(seconds=1)},
        "end": {"valid_from": ISSUED - timedelta(days=1), "valid_until": ISSUED},
    }
    registry = keys().TrustedKeyRegistry(
        {} if case == "unknown" else {"test-key": trusted(**changes[case])}
    )
    with pytest.raises(module().AttestationError) as exc:
        module().verify_signed_workflow_event(signed(), registry)
    assert str(exc.value) == code


@pytest.mark.parametrize(
    "field,value",
    [
        ("card", 164),
        ("repo_id", 1),
        ("actor_id", "00000000-0000-4000-8000-000000000099"),
        ("signature", None),
    ],
)
def test_tampering_fails_signature(field, value):
    data = signed().model_dump(mode="json")
    if field == "card":
        data["payload"]["record"][field] = value
    elif field == "signature":
        raw = bytearray(base64.b64decode(data[field]))
        raw[0] ^= 1
        data[field] = base64.b64encode(raw).decode("ascii")
    else:
        data["payload"][field] = value
    with pytest.raises(module().AttestationError) as exc:
        module().verify_signed_workflow_event(
            module().parse_signed_workflow_comment(comment(data)),
            keys().TrustedKeyRegistry({"test-key": trusted()}),
        )
    assert str(exc.value) == "invalid_signature"


def test_alias_cannot_bypass_revocation():
    with pytest.raises(ValueError):
        keys().TrustedKeyRegistry(
            {"test-key": trusted(revoked=True), "alias": trusted(key_id="alias")}
        )


def test_registry_copies_input_and_key_is_frozen():
    entry = trusted()
    source = {"test-key": entry}
    registry = keys().TrustedKeyRegistry(source)
    source.clear()
    assert registry.get("test-key") is entry
    with pytest.raises(AttributeError):
        entry.revoked = True


@pytest.mark.parametrize(
    "changes",
    [
        {"key_id": "bad id"},
        {"public_key": bytes(31)},
        {"public_key": bytearray(PUBLIC)},
        {"valid_from": ISSUED.replace(tzinfo=None)},
        {"valid_from": ISSUED.astimezone(__import__("datetime").timezone(timedelta(hours=1)))},
        {"valid_until": ISSUED},
        {"revoked": 1},
    ],
)
def test_invalid_registry_configuration(changes):
    with pytest.raises(ValueError):
        trusted(**changes)


def test_registry_rejects_mismatched_identifier():
    with pytest.raises(ValueError):
        keys().TrustedKeyRegistry({"different": trusted()})


def test_signed_human_claim_does_not_invoke_approval(monkeypatch):
    from app.mission import approval_service

    def forbidden(*args, **kwargs):
        pytest.fail("signature verification must not invoke approval service")

    for name in dir(approval_service):
        if not name.startswith("_") and callable(getattr(approval_service, name)):
            monkeypatch.setattr(approval_service, name, forbidden)
    result = module().verify_signed_workflow_event(
        signed(human=True), keys().TrustedKeyRegistry({"test-key": trusted()})
    )
    assert result.payload.actor_class == "human"
    assert result.payload.run_id is None
    assert set(result.__slots__) == {"payload", "key_id"}

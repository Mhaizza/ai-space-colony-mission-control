"""Synthetic 54-A principal fixtures, never actual custody or account evidence."""

import json


def entry(kind="worker", *, login="fixture-worker", actor=101):
    result = {
        "github_login": login,
        "github_actor_id": actor,
        "trust_class": kind,
        "custody_attestation": {
            "attestation_reference": f"owner-proof-{actor}",
            "attested_at": "2025-01-01T00:00:00Z",
            "attested_by": "fixture-external-owner",
            "credential_epoch": f"epoch-{actor}",
            "credential_class": kind,
            "isolated": True,
        },
    }
    if kind == "worker":
        result.update(
            worker_identity="codex",
            allowed_roles=["gameplay-engineer"],
            declarable_identities=["codex"],
        )
    return result


def raw(*principals):
    return json.dumps({"schema_version": 1, "principals": list(principals)})

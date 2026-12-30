# ruff: noqa: INP001
"""Tests for principal registry parsing and redaction."""

from __future__ import annotations

import pytest

from app.mission.principal_registry import parse_principal_registry_json
from app.mission.redaction import redact_secrets, scrub_mapping
from tests.mission.registry_fixtures import entry, raw


def test_principal_registry_rejects_unknown_role() -> None:
    principal = entry()
    principal["allowed_roles"] = ["not-a-real-role"]
    with pytest.raises(ValueError, match="allowed_roles"):
        parse_principal_registry_json(raw(principal))


def test_principal_registry_rejects_overlapping_duplicate_login() -> None:
    human = entry("human", login="same", actor=101)
    reviewer = entry("reviewer", login="Same", actor=102)
    with pytest.raises(ValueError, match="duplicate_login"):
        parse_principal_registry_json(raw(human, reviewer))


def test_redaction_scrubs_token_material() -> None:
    text = "Authorization: Bearer ghp_secret_value and token=ghp_secret_value"
    redacted = redact_secrets(text, secrets=["ghp_secret_value"])
    assert "ghp_secret_value" not in redacted
    assert "[REDACTED]" in redacted

    payload = scrub_mapping(
        {"authorization": "Bearer ghp_secret_value", "nested": {"token": "x"}},
        secrets=["ghp_secret_value"],
    )
    assert payload["authorization"] == "[REDACTED]"
    assert payload["nested"]["token"] == "[REDACTED]"

"""Closed v2 envelope parsing; fixtures contain no operational credentials."""

from __future__ import annotations

import base64
import importlib
import json
from copy import deepcopy
from typing import Any

import pytest


def envelope_data() -> dict[str, Any]:
    return {
        "payload": {
            "version": 2,
            "event_id": "00000000-0000-4000-8000-000000000001",
            "operation_id": "00000000-0000-4000-8000-000000000002",
            "actor_id": "00000000-0000-4000-8000-000000000003",
            "run_id": "00000000-0000-4000-8000-000000000004",
            "actor_class": "worker",
            "repo_id": 1291594730,
            "issued_at": "2026-09-26T10:00:00Z",
            "record": {
                "type": "start_task",
                "card": 163,
                "worker": "cursor",
                "role": "gameplay-engineer",
                "artifact": None,
                "head": None,
                "result": None,
                "supersedes": None,
            },
        },
        "key_id": "test-key",
        "signature": base64.b64encode(bytes(64)).decode("ascii"),
    }


def comment(data: dict[str, Any]) -> str:
    return "<!-- ai-workflow-record:v2\n" + json.dumps(data) + "\n-->"


def module() -> Any:
    return importlib.import_module("app.mission.workflow_attestation")


def assert_error(body: str, code: str) -> None:
    api = module()
    with pytest.raises(api.AttestationError) as exc:
        api.parse_signed_workflow_comment(body)
    assert exc.value.code == code
    assert str(exc.value) == code


def test_valid_start_task_preserves_typed_fields() -> None:
    event = module().parse_signed_workflow_comment(comment(envelope_data()))
    assert event.payload.repo_id == 1291594730
    assert event.payload.record["card"] == 163
    assert event.payload.record["artifact"] is None
    assert event.key_id == "test-key"


def test_validated_record_cannot_be_mutated_through_a_reference() -> None:
    event = module().parse_signed_workflow_comment(comment(envelope_data()))
    with pytest.raises(TypeError):
        event.payload.record["card"] = 164
    assert event.payload.record["card"] == 163


@pytest.mark.parametrize(
    "body",
    [
        "อ่านรูปแบบ ai-workflow-record:v2 ในคู่มือ",
        "<!-- ai-workflow-record:v2 {}",
        "<!-- ai-workflow-record:v3 {} -->",
        "<!-- ai-workflow-record:v20 {} -->",
    ],
)
def test_prose_or_incomplete_marker_is_not_a_record(body: str) -> None:
    assert_error(body, "invalid_marker")


def test_duplicate_and_mixed_markers_are_rejected() -> None:
    body = comment(envelope_data())
    for extra in [body, "<!-- ai-workflow-record:v2", "<!-- ai-workflow-record:v1 {} -->"]:
        assert_error(body + extra, "invalid_marker")


def test_nested_duplicate_key_is_rejected_before_schema_validation() -> None:
    body = comment(envelope_data()).replace('"card": 163', '"card": 163, "card": 164')
    assert_error(body, "duplicate_key")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("version", True),
        ("version", 2.0),
        ("version", "2"),
        ("version", 3),
        ("repo_id", True),
        ("repo_id", 0),
        ("repo_id", 1.5),
        ("repo_id", "123"),
        ("event_id", "not-a-uuid"),
        ("actor_id", "00000000000040008000000000000003"),
        ("issued_at", "2026-02-30T10:00:00Z"),
        ("issued_at", "2026-09-26T10:00:00+00:00"),
        ("issued_at", "2026-09-26T10:00:00.123Z"),
        ("actor_class", "admin"),
        ("run_id", None),
        ("unknown_field", "not-accepted"),
    ],
)
def test_invalid_payload_field_fails_closed(field: str, value: object) -> None:
    data = envelope_data()
    data["payload"][field] = value
    assert_error(comment(data), "invalid_schema")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("card", True),
        ("supersedes", True),
        ("role", "planner"),
        ("artifact", "unqualified"),
        ("head", "abcdef"),
        ("extra", "value"),
        ("worker", ["cursor"]),
        ("result", {"anything": "nested"}),
    ],
)
def test_invalid_inner_record_keeps_v1_rules(field: str, value: object) -> None:
    data = envelope_data()
    data["payload"]["record"][field] = value
    assert_error(comment(data), "invalid_schema")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("key_id", ""),
        ("key_id", "key space"),
        ("key_id", "กุญแจ"),
        ("signature", "!"),
        ("signature", base64.b64encode(bytes(63)).decode()),
        ("signature", "A" * 85 + "B=="),
        ("signature", "A" * 86 + "==\n"),
        ("token", "secret-value"),
    ],
)
def test_invalid_envelope_and_base64_are_rejected(field: str, value: object) -> None:
    data = envelope_data()
    data[field] = value
    assert_error(comment(data), "invalid_schema")


def test_missing_fields_and_bad_json_are_rejected() -> None:
    data = envelope_data()
    del data["payload"]["record"]["supersedes"]
    assert_error(comment(data), "invalid_schema")
    assert_error("<!-- ai-workflow-record:v2 {bad json} -->", "invalid_schema")


def test_human_run_id_is_null_and_cannot_be_a_worker_run() -> None:
    data = envelope_data()
    data["payload"]["actor_class"] = "human"
    assert_error(comment(data), "invalid_schema")
    data["payload"]["run_id"] = None
    event = module().parse_signed_workflow_comment(comment(data))
    assert event.payload.run_id is None


def test_size_limit_counts_utf8_bytes_including_surrounding_prose() -> None:
    body = comment(envelope_data())
    at_limit = body + " " * (16384 - len(body.encode("utf-8")))
    assert module().parse_signed_workflow_comment(at_limit).payload.record["card"] == 163
    assert_error(at_limit + " ", "payload_too_large")
    assert_error(body + "ก" * 6000, "payload_too_large")


def test_deep_json_and_invalid_unicode_return_safe_schema_error() -> None:
    assert_error(
        "<!-- ai-workflow-record:v2 " + "[" * 2000 + "0" + "]" * 2000 + " -->", "invalid_schema"
    )
    assert_error("\ud800" + comment(envelope_data()), "invalid_schema")


def test_review_record_with_unicode_path_is_valid() -> None:
    data = deepcopy(envelope_data())
    data["payload"]["actor_class"] = "reviewer"
    data["payload"]["record"] = {
        "type": "review_result",
        "card": 163,
        "worker": "chatgpt-reviewer",
        "role": "qa-reviewer",
        "artifact": "path:self#docs/ทดสอบ.md",
        "head": "a" * 40,
        "result": "approved",
        "supersedes": None,
    }
    event = module().parse_signed_workflow_comment(comment(data))
    assert event.payload.record["artifact"] == "path:self#docs/ทดสอบ.md"


GOLDEN_START = (
    b'{"actor_class":"worker","actor_id":"00000000-0000-4000-8000-000000000003",'
    b'"event_id":"00000000-0000-4000-8000-000000000001","issued_at":"2026-09-26T10:00:00Z",'
    b'"operation_id":"00000000-0000-4000-8000-000000000002",'
    b'"record":{"artifact":null,"card":163,"head":null,"result":null,'
    b'"role":"gameplay-engineer","supersedes":null,"type":"start_task","worker":"cursor"},'
    b'"repo_id":1291594730,"run_id":"00000000-0000-4000-8000-000000000004","version":2}'
)

GOLDEN_REVIEW = (
    b'{"actor_class":"reviewer","actor_id":"00000000-0000-4000-8000-000000000003",'
    b'"event_id":"00000000-0000-4000-8000-000000000001","issued_at":"2026-09-26T10:00:00Z",'
    b'"operation_id":"00000000-0000-4000-8000-000000000002",'
    b'"record":{"artifact":"path:self#docs/\\u0e17\\u0e14\\u0e2a\\u0e2d\\u0e1a.md",'
    b'"card":163,"head":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","result":"approved",'
    b'"role":"qa-reviewer","supersedes":null,"type":"review_result","worker":"chatgpt-reviewer"},'
    b'"repo_id":1291594730,"run_id":"00000000-0000-4000-8000-000000000004","version":2}'
)


def test_canonical_payload_matches_independent_golden_bytes() -> None:
    api = module()
    event = api.parse_signed_workflow_comment(comment(envelope_data()))
    assert api.canonical_payload_bytes(event.payload) == GOLDEN_START


@pytest.mark.parametrize(
    ("original", "replacement"),
    [
        ('"card": 163', '"card": 163, "c\\u0061rd": 164'),
        ('"version": 2', '"version": 2, "v\\u0065rsion": 2'),
        ('"key_id": "test-key"', '"key_id": "test-key", "key\\u005fid": "alias"'),
    ],
)
def test_duplicate_decoded_json_keys_are_rejected(original: str, replacement: str) -> None:
    assert_error(comment(envelope_data()).replace(original, replacement), "duplicate_key")


def test_key_order_and_comment_whitespace_do_not_change_signing_bytes() -> None:
    api = module()
    first = api.parse_signed_workflow_comment(comment(envelope_data()))
    other = envelope_data()
    other["payload"] = dict(reversed(list(other["payload"].items())))
    other["payload"]["record"] = dict(reversed(list(other["payload"]["record"].items())))
    text = "<!-- ai-workflow-record:v2\n" + json.dumps(other, indent=2) + "\n-->"
    second = api.parse_signed_workflow_comment(text)
    assert api.canonical_payload_bytes(first.payload) == GOLDEN_START
    assert api.canonical_payload_bytes(second.payload) == GOLDEN_START


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("card", 164),
        ("actor_id", "00000000-0000-4000-8000-000000000099"),
        ("issued_at", "2026-09-26T10:00:01Z"),
    ],
)
def test_changing_signed_claim_changes_canonical_bytes(field: str, value: object) -> None:
    data = envelope_data()
    target = data["payload"]["record"] if field == "card" else data["payload"]
    target[field] = value
    api = module()
    event = api.parse_signed_workflow_comment(comment(data))
    assert api.canonical_payload_bytes(event.payload) != GOLDEN_START


def test_unicode_uses_ascii_escapes_without_normalizing_path() -> None:
    data = envelope_data()
    data["payload"]["actor_class"] = "reviewer"
    data["payload"]["record"] = {
        "type": "review_result",
        "card": 163,
        "worker": "chatgpt-reviewer",
        "role": "qa-reviewer",
        "artifact": "path:self#docs/ทดสอบ.md",
        "head": "a" * 40,
        "result": "approved",
        "supersedes": None,
    }
    api = module()
    raw = api.canonical_payload_bytes(api.parse_signed_workflow_comment(comment(data)).payload)
    assert raw == GOLDEN_REVIEW
    assert b'"artifact":"path:self#docs/\\u0e17\\u0e14\\u0e2a\\u0e2d\\u0e1a.md"' in raw
    assert json.loads(raw)["record"]["artifact"] == "path:self#docs/ทดสอบ.md"

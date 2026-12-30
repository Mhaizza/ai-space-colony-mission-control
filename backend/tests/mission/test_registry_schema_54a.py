# ruff: noqa: INP001
"""54-A registry schema/settings boundary; synthetic identities only."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.mission.authorization import authorize_record_author
from app.mission.principal_registry import parse_principal_registry_json
from app.mission.workflow_record import parse_workflow_record_payload
from tests.mission.registry_fixtures import entry, raw

SENTINEL = "dummy-never-disclose-54a-8G4J"
BACKEND = Path(__file__).resolve().parents[2]


def config(registry="", *, enabled=False, **overrides):
    return Settings(
        _env_file=None,
        auth_mode="local",
        local_auth_token="fixture-token-" + "x" * 60,
        base_url="http://localhost:8000",
        github_pat="fixture-read-only-token" if enabled else "",
        mc_principal_registry_json=registry,
        **overrides,
    )


def test_versioned_metadata_and_immutable_registry():
    worker = entry(login="Fixture-WORKER")
    reviewer = entry("reviewer", login="fixture-reviewer[bot]", actor=102)
    owner = entry("human", login="fixture-human", actor=103)
    registry = parse_principal_registry_json(raw(worker, reviewer, owner))
    principal = registry.get("fixture-worker")
    assert principal.github_login == "fixture-worker"
    assert principal.github_actor_id == 101
    assert principal.custody_attestation.attested_by == "fixture-external-owner"
    assert principal.custody_attestation.credential_class == "worker"
    assert principal.custody_attestation.isolated is True
    assert registry.get("FIXTURE-WORKER") is principal
    assert registry.get("fixture-reviewer[bot]").trust_class == "reviewer"
    with pytest.raises(TypeError):
        registry.entries_by_login["other"] = principal


@pytest.mark.parametrize(
    "text",
    [
        '{"principals":[]}',
        '{"schema_version":true,"principals":[]}',
        '{"schema_version":1.0,"principals":[]}',
        '{"schema_version":2,"principals":[]}',
        '{"schema_version":1,"principals":null}',
        '{"schema_version":1,"principals":{} }',
        '{"schema_version":1,"principals":[],"extra":1}',
        '{"schema_version":1,"schema_version":1,"principals":[]}',
        r'{"schema_version":1,"principals":[],"principa\u006cs":[]}',
        '{"schema_version":1,"principals":[{"github_login":"x","github_login":"x"}]}',
        '{"schema_version":1,"principals":[NaN]}',
        '{"schema_version":1,"principals":[]} invalid',
        " " * 65537,
        "[" * 1500,
        "\ud800",
    ],
    ids=[f"invalid-{i}" for i in range(15)],
)
def test_rejects_invalid_envelope(text):
    with pytest.raises(ValueError, match="MC_PRINCIPAL_REGISTRY_JSON"):
        parse_principal_registry_json(text)


@pytest.mark.parametrize(
    "field,value",
    [
        ("github_login", " fixture-worker"),
        ("github_login", "fixture-worker "),
        ("github_login", "-fixture"),
        ("github_login", "fixturé-worker"),
        ("github_login", "x" * 50),
        ("github_actor_id", True),
        ("github_actor_id", "101"),
        ("github_actor_id", 0),
        ("github_actor_id", -1),
        ("github_actor_id", 1.5),
        ("trust_class", []),
        ("trust_class", "admin"),
        ("worker_identity", []),
        ("worker_identity", "human"),
        ("allowed_roles", ["qa-reviewer"]),
        ("allowed_roles", ["human-owner"]),
        ("allowed_roles", ["not-a-real-role"]),
        ("allowed_roles", ["gameplay-engineer"] * 2),
        ("allowed_roles", ["gameplay-engineer", True]),
        ("allowed_roles", "gameplay-engineer"),
        ("declarable_identities", ["codex", "codex"]),
        ("declarable_identities", ["human"]),
        ("declarable_identities", [False]),
    ],
)
def test_rejects_bad_entry_field(field, value):
    principal = entry()
    principal[field] = value
    with pytest.raises(ValueError, match="MC_PRINCIPAL_REGISTRY_JSON"):
        parse_principal_registry_json(raw(principal))


@pytest.mark.parametrize(
    "field,value",
    [
        ("attestation_reference", "x" * 257),
        ("attestation_reference", "https://example.invalid/a"),
        ("attestation_reference", "../a"),
        ("attestation_reference", ""),
        ("attestation_reference", "ghp_not-a-real-secret"),
        ("attested_by", "fixture-bot[bot]"),
        ("attested_by", " foo"),
        ("attested_by", False),
        ("attested_at", "2025-01-01"),
        ("attested_at", "2025-01-01T00:00:00+07:00"),
        ("attested_at", "2025-01-01T00:00:00-00:00"),
        ("attested_at", "2025-02-30T00:00:00Z"),
        ("attested_at", (datetime.now(UTC) + timedelta(days=1)).isoformat()),
        ("credential_epoch", ""),
        ("credential_epoch", False),
        ("credential_class", "human"),
        ("isolated", 1),
        ("isolated", "true"),
        ("isolated", False),
        ("unapproved_extra", 1),
    ],
)
def test_rejects_bad_attestation_field(field, value):
    principal = entry()
    principal["custody_attestation"][field] = value
    with pytest.raises(ValueError, match="MC_PRINCIPAL_REGISTRY_JSON"):
        parse_principal_registry_json(raw(principal))


@pytest.mark.parametrize(
    "field",
    [
        "worker_identity",
        "allowed_roles",
        "declarable_identities",
        "github_actor_id",
        "custody_attestation",
    ],
)
def test_required_entry_fields_cannot_be_omitted(field):
    principal = entry()
    del principal[field]
    with pytest.raises(ValueError, match="MC_PRINCIPAL_REGISTRY_JSON"):
        parse_principal_registry_json(raw(principal))


@pytest.mark.parametrize("field", list(entry()["custody_attestation"]))
def test_required_attestation_fields_cannot_be_omitted(field):
    principal = entry()
    del principal["custody_attestation"][field]
    with pytest.raises(ValueError, match="MC_PRINCIPAL_REGISTRY_JSON"):
        parse_principal_registry_json(raw(principal))


@pytest.mark.parametrize("kind", ["human", "reviewer"])
@pytest.mark.parametrize("field", ["worker_identity", "allowed_roles", "declarable_identities"])
def test_nonworkers_reject_fields_even_empty(kind, field):
    principal = entry(kind)
    principal[field] = []
    with pytest.raises(ValueError, match="MC_PRINCIPAL_REGISTRY_JSON"):
        parse_principal_registry_json(raw(principal))


@pytest.mark.parametrize("kind", ["login", "actor", "reference", "epoch"])
def test_rejects_duplicates_across_classes(kind):
    first = entry()
    second = entry("reviewer", login="fixture-reviewer", actor=102)
    if kind == "login":
        second["github_login"] = "FIXTURE-WORKER"
    elif kind == "actor":
        second["github_actor_id"] = first["github_actor_id"]
    elif kind == "reference":
        second["custody_attestation"]["attestation_reference"] = first["custody_attestation"][
            "attestation_reference"
        ]
    elif kind == "epoch":
        second["custody_attestation"]["credential_epoch"] = first["custody_attestation"][
            "credential_epoch"
        ]
    with pytest.raises(ValueError, match="MC_PRINCIPAL_REGISTRY_JSON"):
        parse_principal_registry_json(raw(first, second))


def test_input_and_opaque_bounds():
    principal = entry()
    principal["custody_attestation"]["attestation_reference"] = "x" * 256
    principal["custody_attestation"]["credential_epoch"] = "x" * 256
    assert parse_principal_registry_json(raw(principal)).workers()
    explicit_empty = raw()
    assert not parse_principal_registry_json(
        explicit_empty + " " * (65536 - len(explicit_empty))
    ).workers()
    with pytest.raises(ValueError, match="MC_PRINCIPAL_REGISTRY_JSON"):
        parse_principal_registry_json(explicit_empty + " " * (65537 - len(explicit_empty)))


def test_entry_count_bound():
    # Blob size and array count are independent checks.
    principals = [{"invalid": True}] * 257
    with pytest.raises(ValueError, match="principals_limit"):
        parse_principal_registry_json(raw(*principals))


@pytest.mark.parametrize("blank", ["", " \t\n"])
def test_disabled_blank_allowed_enabled_blank_rejected(blank):
    disabled = config(blank)
    assert not disabled.github_adapter_enabled
    assert not disabled.principal_registry.entries_by_login
    with pytest.raises((ValueError, RuntimeError), match="MC_PRINCIPAL_REGISTRY_JSON"):
        config(blank, enabled=True)


@pytest.mark.parametrize("enabled", [False, True])
def test_malformed_or_legacy_settings_rejected_with_no_raw_error(enabled):
    for invalid in (SENTINEL, json.dumps({"principals": [{"github_login": SENTINEL}]})):
        with pytest.raises((ValueError, RuntimeError)) as caught:
            config(invalid, enabled=enabled)
        error = caught.value
        assert SENTINEL not in str(error)
        assert SENTINEL not in repr(error)
        if isinstance(error, ValidationError):
            assert SENTINEL not in str(error.errors())
            assert SENTINEL not in error.json()


@pytest.mark.parametrize("enabled", [True, False])
def test_explicit_empty_and_partial_configs_safe(enabled):
    empty = config(raw(), enabled=enabled)
    assert empty.github_adapter_enabled is enabled
    assert empty.principal_registry is empty.principal_registry
    assert not empty.principal_registry.entries_by_login
    only_worker = config(raw(entry()), enabled=enabled).principal_registry
    for payload in (
        {
            "type": "review_result",
            "worker": "chatgpt-reviewer",
            "role": "qa-reviewer",
            "result": "approved",
        },
        {"type": "human_approval", "worker": "human", "role": "human-owner", "result": None},
    ):
        p = parse_workflow_record_payload(
            json.dumps(
                dict(card=210, artifact="pr:self#211", head="a" * 40, supersedes=None, **payload)
            )
        )
        assert p.ok
        assert not authorize_record_author(
            record=p.record, github_login="fixture-worker", registry=only_worker
        ).ok
        assert not authorize_record_author(
            record=p.record, github_login="fixture-external-owner", registry=only_worker
        ).ok


def test_invalid_config_startup_stderr_never_contains_raw_sentinel():
    # Import-time settings construction is the actual startup path. No DB/network calls.
    env = {
        key: os.environ[key]
        for key in ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "PATHEXT")
        if key in os.environ
    }
    env.update(
        AUTH_MODE="local",
        LOCAL_AUTH_TOKEN="fixture-token-" + "x" * 60,
        BASE_URL="http://localhost:8000",
        GITHUB_PAT="fixture-read-only-token",
        MC_PRINCIPAL_REGISTRY_JSON=json.dumps({"principals": [{"github_login": SENTINEL}]}),
        PYTHONDONTWRITEBYTECODE="1",
    )
    completed = subprocess.run(
        [sys.executable, "-B", "-c", "import app.main"],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert completed.returncode != 0
    assert "MC_PRINCIPAL_REGISTRY_JSON" in completed.stderr
    assert SENTINEL not in completed.stdout + completed.stderr


def test_direct_invalid_type_never_leaks():
    with pytest.raises((ValueError, RuntimeError)) as caught:
        config({"sentinel": SENTINEL}, enabled=True)
    assert SENTINEL not in str(caught.value)
    if isinstance(caught.value, ValidationError):
        assert SENTINEL not in str(caught.value.errors())
        assert SENTINEL not in caught.value.json()


def test_valid_registry_not_exposed_in_other_settings_validation_error():
    principal = entry()
    principal["custody_attestation"]["attestation_reference"] = SENTINEL
    registry = raw(principal)
    accepted = config(registry, enabled=True)
    assert SENTINEL not in repr(accepted)
    assert SENTINEL not in accepted.model_dump_json()
    with pytest.raises(ValidationError) as caught:
        config(registry, enabled=True, github_run_startup_probes=False)
    assert "GITHUB_RUN_STARTUP_PROBES" in str(caught.value)
    assert SENTINEL not in str(caught.value)
    assert SENTINEL not in repr(caught.value)
    assert SENTINEL not in str(caught.value.errors())
    assert SENTINEL not in caught.value.json()


def test_settings_model_copy_does_not_admit_unvalidated_registry_or_transport():
    settings = config(raw(), enabled=True)
    for update in (
        {"mc_principal_registry_json": SENTINEL},
        {"github_pat": "rotated-without-probe"},
    ):
        copied = settings.model_copy(update=update)
        with pytest.raises(RuntimeError, match="MC_PRINCIPAL_REGISTRY_JSON"):
            _ = copied.principal_registry


@pytest.mark.asyncio
async def test_unvalidated_registry_stops_before_adapter_client(monkeypatch):
    from fastapi import FastAPI

    import app.main as main

    modified = config(raw(), enabled=True).model_copy(
        update={"mc_principal_registry_json": SENTINEL}
    )
    monkeypatch.setattr(main, "settings", modified)
    monkeypatch.setattr(main, "GitHubReadClient", lambda **_: pytest.fail("unexpected client"))
    with pytest.raises(RuntimeError) as caught:
        await main._start_github_adapter(FastAPI())
    assert SENTINEL not in str(caught.value)


def test_manual_refresh_unvalidated_registry_is_safe_http_response(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api import mission
    from app.api.deps import require_user_auth
    from app.db.session import get_session

    modified = config(raw(), enabled=True).model_copy(
        update={"mc_principal_registry_json": SENTINEL}
    )
    monkeypatch.setattr(mission, "settings", modified)
    monkeypatch.setattr(mission, "GitHubReadClient", lambda **_: pytest.fail("unexpected client"))
    app = FastAPI()
    app.include_router(mission.router)
    app.dependency_overrides[require_user_auth] = lambda: object()
    app.dependency_overrides[get_session] = lambda: object()

    with TestClient(app) as client:
        response = client.post("/mission/refresh")
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "github_registry_invalid"
    assert SENTINEL not in response.text


@pytest.mark.asyncio
async def test_startup_poller_manual_refresh_share_one_validated_registry(monkeypatch):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    from fastapi import FastAPI, Request

    import app.main as main
    from app.api import mission

    settings = config(raw(entry()), enabled=True)
    events = []
    registries = []
    targets = []
    probe_targets = []
    ticks = []

    class Client:
        def __init__(self, *, token):
            assert token == settings.github_pat
            events.append("client")

        async def aclose(self):
            events.append("close")

    class Poller:
        def __init__(self, *, interval_seconds, tick):
            ticks.append(tick)

        def start(self):
            assert events == ["client", "probe"]
            events.append("poll-start")

    class Service:
        def __init__(self, *, registry, config, **kwargs):
            registries.append(registry)
            targets.append(config)

        async def run(self, session):
            return SimpleNamespace(
                ok=True,
                partial=False,
                projected=0,
                quarantined=0,
                tombstoned=0,
                errors=[],
                effective_assignments={},
            )

    async def probe(*args, **kwargs):
        events.append("probe")
        probe_targets.append(kwargs)

    @asynccontextmanager
    async def session_context():
        yield object()

    async def no_side_effects(*args, **kwargs):
        return None

    monkeypatch.setattr(main, "settings", settings)
    monkeypatch.setattr(mission, "settings", settings)
    for module in (main, mission):
        monkeypatch.setattr(module, "GitHubReadClient", Client)
        monkeypatch.setattr(module, "GitHubSyncService", Service)
    monkeypatch.setattr(main, "run_startup_probes", probe)
    monkeypatch.setattr(main, "PollingScheduler", Poller)
    monkeypatch.setattr(main, "async_session_maker", session_context)
    monkeypatch.setattr(main, "purge_tombstoned", no_side_effects)
    monkeypatch.setattr(main, "evaluate_triggers", no_side_effects)

    app = FastAPI()
    await main._start_github_adapter(app)
    assert app.state.github_probed_adapter is settings.github_adapter_config
    assert settings.github_adapter_config is settings.github_adapter_config
    await ticks[0]()
    request = Request({"type": "http", "app": app})
    await mission.refresh_mission_projection(request=request, auth=object(), session=object())
    assert len(registries) == 2
    assert registries[0] is settings.principal_registry
    assert registries[1] is registries[0]
    assert targets[0] == targets[1]
    assert probe_targets[0]["project_owner"] == targets[0].project_owner
    assert probe_targets[0]["project_number"] == targets[0].project_number
    assert [(r.owner, r.repo) for r in probe_targets[0]["repos"]] == [
        (targets[0].self_owner, targets[0].self_repo),
        (targets[0].mission_control_owner, targets[0].mission_control_repo),
    ]
    assert events == ["client", "probe", "poll-start", "client", "close"]

    # An in-process transport/registry substitution is not a verified restart.
    monkeypatch.setattr(
        main, "settings", settings.model_copy(update={"github_pat": "rotated-unprobed"})
    )
    with pytest.raises(RuntimeError, match="MC_PRINCIPAL_REGISTRY_JSON"):
        await ticks[0]()
    assert len(registries) == 2


def test_missing_registry_is_not_an_implicit_enabled_empty_registry(monkeypatch):
    monkeypatch.delenv("MC_PRINCIPAL_REGISTRY_JSON", raising=False)
    with pytest.raises(RuntimeError, match="explicit_registry_required"):
        Settings(
            _env_file=None,
            auth_mode="local",
            local_auth_token="fixture-token-" + "x" * 60,
            base_url="http://localhost:8000",
            github_pat="fixture-read-only-token",
        )


def test_nested_escaped_duplicate_is_rejected_before_collapse():
    original = raw(entry())
    duplicate = original.replace('"isolated": true', '"isolated": true, "isolat\\u0065d": true')
    assert duplicate != original
    with pytest.raises(ValueError, match="duplicate_json_key"):
        parse_principal_registry_json(duplicate)


def test_source_input_change_fails_closed_without_runtime_reparse():
    settings = config(raw(), enabled=True)
    settings.mc_principal_registry_json = raw(entry())
    with pytest.raises(RuntimeError, match="registry_not_validated_for_adapter"):
        _ = settings.principal_registry


def test_explicit_disabled_registry_validated_but_does_not_enable_adapter():
    inert = config(raw(entry("reviewer", login="fixture-reviewer[bot]")))
    assert not inert.github_adapter_enabled
    assert inert.principal_registry.reviewers()[0].github_login == "fixture-reviewer[bot]"


@pytest.mark.asyncio
async def test_background_poller_logs_static_error_without_registry_input(caplog):
    import asyncio
    import logging
    import traceback

    from app.mission.polling import PollingScheduler

    settings = config(raw(), enabled=True).model_copy(
        update={"mc_principal_registry_json": SENTINEL}
    )
    entered = asyncio.Event()

    async def tick():
        entered.set()
        _ = settings.principal_registry

    poller = PollingScheduler(interval_seconds=15, tick=tick)
    with caplog.at_level(logging.ERROR, logger="app.mission.polling"):
        poller.start()
        await asyncio.wait_for(entered.wait(), timeout=3)
        await poller.stop()
    errors = [record for record in caplog.records if record.message == "mission.poller.tick_failed"]
    assert len(errors) == 1
    assert errors[0].exc_info is not None
    output = caplog.text + "".join(traceback.format_exception(*errors[0].exc_info))
    assert "registry_not_validated_for_adapter" in output
    assert SENTINEL not in output


# Reviewer P2: D5 target/transport drift must not change the probed snapshot.
_D5_DRIFT_CASES = [
    ("github_project_owner", SENTINEL),
    ("github_project_number", 99),
    ("github_project_number", 4.0),
    ("github_self_owner", SENTINEL),
    ("github_self_repo", SENTINEL),
    ("github_mission_control_owner", SENTINEL),
    ("github_mission_control_repo", SENTINEL),
    ("github_mission_control_repo", ""),
    ("github_run_startup_probes", False),
    ("github_run_startup_probes", 1),
    ("github_poll_interval_seconds", 30),
    ("github_pat", SENTINEL),
    ("github_pat", ""),
    ("github_pat", []),
    ("mc_principal_registry_json", SENTINEL),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("field,changed", _D5_DRIFT_CASES)
async def test_d5_drift_before_startup_never_constructs_client(monkeypatch, field, changed):
    from fastapi import FastAPI

    import app.main as main

    configured = config(raw(), enabled=True)
    monkeypatch.setattr(main, "settings", configured.model_copy(update={field: changed}))
    monkeypatch.setattr(main, "GitHubReadClient", lambda **_: pytest.fail("unexpected client"))
    with pytest.raises(RuntimeError, match="MC_PRINCIPAL_REGISTRY_JSON") as caught:
        await main._start_github_adapter(FastAPI())
    assert SENTINEL not in str(caught.value)


@pytest.mark.asyncio
@pytest.mark.parametrize("field,changed", _D5_DRIFT_CASES)
async def test_d5_drift_during_awaited_probes_closes_client_without_polling(
    monkeypatch, field, changed
):
    import asyncio

    from fastapi import FastAPI

    import app.main as main

    configured = config(raw(), enabled=True)
    clients = []
    seen = []

    class Client:
        def __init__(self, *, token):
            self.closed = False
            clients.append(self)

        async def aclose(self):
            self.closed = True

    async def probe(_client, *, project_owner, project_number, repos):
        seen.append((project_owner, project_number, tuple((r.owner, r.repo) for r in repos)))
        await asyncio.sleep(0)
        setattr(configured, field, changed)

    monkeypatch.setattr(main, "settings", configured)
    monkeypatch.setattr(main, "GitHubReadClient", Client)
    monkeypatch.setattr(main, "run_startup_probes", probe)
    monkeypatch.setattr(main, "PollingScheduler", lambda **_: pytest.fail("unexpected polling"))
    app = FastAPI()
    with pytest.raises(RuntimeError, match="MC_PRINCIPAL_REGISTRY_JSON") as caught:
        await main._start_github_adapter(app)
    assert SENTINEL not in str(caught.value)
    assert seen == [
        (
            "Mhaizza",
            4,
            (("Mhaizza", "ai-space-colony-sim"), ("Mhaizza", "ai-space-colony-mission-control")),
        )
    ]
    assert len(clients) == 1 and clients[0].closed
    assert getattr(app.state, "github_poller", None) is None
    assert getattr(app.state, "github_probed_adapter", None) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("field,changed", _D5_DRIFT_CASES)
async def test_d5_drift_after_probes_blocks_poll_and_manual_http_refresh(
    monkeypatch, field, changed
):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import app.main as main
    from app.api import mission
    from app.api.deps import require_user_auth
    from app.db.session import get_session

    configured = config(raw(), enabled=True)
    events = []
    ticks = []

    class Client:
        def __init__(self, *, token):
            events.append("client")

        async def aclose(self):
            events.append("close")

    class Poller:
        def __init__(self, *, interval_seconds, tick):
            ticks.append(tick)

        def start(self):
            events.append("poll-start")

    async def probe(*args, **kwargs):
        events.append("probe")

    for module in (main, mission):
        monkeypatch.setattr(module, "settings", configured)
        monkeypatch.setattr(module, "GitHubReadClient", Client)
        monkeypatch.setattr(module, "GitHubSyncService", lambda **_: pytest.fail("unexpected sync"))
    monkeypatch.setattr(main, "run_startup_probes", probe)
    monkeypatch.setattr(main, "PollingScheduler", Poller)

    app = FastAPI()
    app.include_router(mission.router)
    app.dependency_overrides[require_user_auth] = lambda: object()
    app.dependency_overrides[get_session] = lambda: object()
    await main._start_github_adapter(app)
    setattr(configured, field, changed)
    with pytest.raises(RuntimeError, match="MC_PRINCIPAL_REGISTRY_JSON") as caught:
        await ticks[0]()
    assert SENTINEL not in str(caught.value)
    with TestClient(app) as test_client:
        response = test_client.post("/mission/refresh")
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "github_registry_invalid"
    assert SENTINEL not in response.text
    assert events == ["client", "probe", "poll-start"]


def test_manual_refresh_cannot_run_without_successful_probe_snapshot(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api import mission
    from app.api.deps import require_user_auth
    from app.db.session import get_session

    monkeypatch.setattr(mission, "settings", config(raw(), enabled=True))
    attempts = []

    def unexpected_client(**_):
        attempts.append("client")
        raise RuntimeError("unexpected client")

    monkeypatch.setattr(mission, "GitHubReadClient", unexpected_client)
    app = FastAPI()
    app.include_router(mission.router)
    app.dependency_overrides[require_user_auth] = lambda: object()
    app.dependency_overrides[get_session] = lambda: object()
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post("/mission/refresh")
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "github_registry_invalid"
    assert not attempts


def test_adapter_snapshot_is_immutable_and_redacted():
    from dataclasses import FrozenInstanceError

    principal = entry()
    principal["custody_attestation"]["attestation_reference"] = SENTINEL
    configured = config(raw(principal), enabled=True)
    snapshot = configured.github_adapter_config
    assert snapshot.registry is configured.principal_registry
    assert snapshot is configured.github_adapter_config
    assert SENTINEL not in repr(snapshot)
    assert configured.github_pat not in repr(snapshot)
    with pytest.raises(FrozenInstanceError):
        snapshot.self_repo = "unprobed"


@pytest.mark.asyncio
async def test_replacing_entire_settings_after_d5_requires_new_probe(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import app.main as main
    from app.api import mission
    from app.api.deps import require_user_auth
    from app.db.session import get_session

    initial = config(raw(), enabled=True)
    replacement = config(raw(), enabled=True, github_self_repo="other-repo")
    events = []
    ticks = []

    class Client:
        def __init__(self, *, token):
            events.append("client")

        async def aclose(self):
            events.append("close")

    class Poller:
        def __init__(self, *, interval_seconds, tick):
            ticks.append(tick)

        def start(self):
            events.append("poll-start")

    async def probe(*args, **kwargs):
        events.append("probe")

    monkeypatch.setattr(main, "settings", initial)
    monkeypatch.setattr(main, "GitHubReadClient", Client)
    monkeypatch.setattr(main, "GitHubSyncService", lambda **_: pytest.fail("unexpected sync"))
    monkeypatch.setattr(main, "run_startup_probes", probe)
    monkeypatch.setattr(main, "PollingScheduler", Poller)
    monkeypatch.setattr(mission, "GitHubReadClient", Client)
    monkeypatch.setattr(mission, "GitHubSyncService", lambda **_: pytest.fail("unexpected sync"))
    app = FastAPI()
    app.include_router(mission.router)
    app.dependency_overrides[require_user_auth] = lambda: object()
    app.dependency_overrides[get_session] = lambda: object()
    await main._start_github_adapter(app)
    assert app.state.github_probed_adapter is initial.github_adapter_config
    monkeypatch.setattr(main, "settings", replacement)
    monkeypatch.setattr(mission, "settings", replacement)
    with pytest.raises(RuntimeError, match="adapter_config_restart_required"):
        await ticks[0]()
    with TestClient(app) as client:
        response = client.post("/mission/refresh")
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "github_registry_invalid"
    assert events == ["client", "probe", "poll-start"]

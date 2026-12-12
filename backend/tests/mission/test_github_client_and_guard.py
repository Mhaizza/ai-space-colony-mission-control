# ruff: noqa: INP001
"""Slice 3 GitHub client, mutation allowlist, and partial-read safety tests."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.mutation_guard import (
    MUTATION_ALLOWLIST,
    MUTATIONS_DISABLED_CODE,
    MutationHardDisableMiddleware,
)
from app.mission.github_client import GitHubReadClient
from app.mission.types import (
    CREATE_APPROVAL_ALLOWLIST_ENTRY,
    MANUAL_REFRESH_ALLOWLIST_ENTRY,
    QuarantineReason,
    SourceType,
)
from app.models.mc_projection import McProjectionRecord


async def _no_sleep(_seconds: float) -> None:
    """Collapse retry backoff so tests stay fast."""
    return None


@pytest.mark.asyncio
async def test_github_client_forbids_graphql_mutation() -> None:
    client = GitHubReadClient(token="test-token", transport=AsyncMock())
    with pytest.raises(ValueError, match="mutations are forbidden"):
        await client.graphql("mutation { updateIssue(input: {}) { issue { id } } }")
    await client.aclose()


@pytest.mark.asyncio
async def test_github_client_forbids_non_allowlisted_rest_path() -> None:
    transport = AsyncMock()
    client = GitHubReadClient(token="test-token", transport=transport)
    with pytest.raises(ValueError, match="allowlist"):
        await client.rest_get("/orgs/foo/repos")
    await client.aclose()


def test_mutation_allowlist_contains_exactly_manual_refresh_and_create_approval() -> None:
    # ADR-23 D8a (Slice 5A Checkpoint D) added exactly one more literal entry
    # (approval creation has no path parameter). The two parameterized D8a
    # decision/supersede routes are matched separately via a strict
    # UUID-segment pattern, not a literal entry -- see
    # tests/mission/test_mutation_guard_approvals.py.
    assert MUTATION_ALLOWLIST == frozenset(
        {MANUAL_REFRESH_ALLOWLIST_ENTRY, CREATE_APPROVAL_ALLOWLIST_ENTRY}
    )
    assert MANUAL_REFRESH_ALLOWLIST_ENTRY == ("POST", "/api/v1/mission/refresh")
    assert CREATE_APPROVAL_ALLOWLIST_ENTRY == ("POST", "/api/v1/mission/approvals")


def test_middleware_allows_only_manual_refresh() -> None:
    probe = FastAPI()

    @probe.post("/api/v1/mission/refresh")
    def refresh() -> dict[str, bool]:
        return {"ok": True}

    @probe.post("/api/v1/boards")
    def boards() -> dict[str, bool]:
        return {"ok": True}

    probe.add_middleware(MutationHardDisableMiddleware, enabled=True)
    client = TestClient(probe)

    allowed = client.post("/api/v1/mission/refresh", json={})
    assert allowed.status_code == 200
    assert allowed.json()["ok"] is True

    blocked = client.post("/api/v1/boards", json={})
    assert blocked.status_code == 405
    assert blocked.json()["code"] == MUTATIONS_DISABLED_CODE


def test_quarantine_reason_codes_are_closed() -> None:
    values = {reason.value for reason in QuarantineReason}
    required = {
        "malformed_record",
        "unauthorized_author",
        "edited_comment",
        "stale_head",
        "cyclic_supersession",
        "duplicate_supersession",
        "cross_card_supersession",
        "conflicting_assignment",
        "partial_read",
    }
    assert required <= values


def test_source_types_closed_github_subset() -> None:
    assert SourceType.GITHUB_PROJECT_ITEM.value == "github_project_item"
    assert SourceType.GITHUB_ISSUE_COMMENT.value == "github_issue_comment"
    # Local sources deferred (Slice 4); not present in Slice 3 GitHub adapter enum.
    assert not hasattr(SourceType, "LOCAL_WORKTREE")


@pytest.mark.asyncio
async def test_partial_read_does_not_infer_deletion(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed child read records an error and does not tombstone prior rows."""
    from app.mission.principal_registry import empty_principal_registry
    from app.mission.sync import GitHubSyncService, SyncConfig, SyncResult

    class FakeSession:
        def __init__(self) -> None:
            self.added: list[Any] = []
            self.committed = 0

        def add(self, obj: Any) -> None:
            self.added.append(obj)

        async def commit(self) -> None:
            self.committed += 1

        async def flush(self) -> None:
            return None

        async def exec(self, _stmt: Any) -> Any:
            class Result:
                def first(self) -> None:
                    return None

                def all(self) -> list[Any]:
                    return []

            return Result()

    class FakeClient:
        async def graphql(self, *_args: Any, **_kwargs: Any) -> Any:
            class Resp:
                status_code = 500
                json_body: dict[str, Any] = {}
                headers: dict[str, str] = {}
                text = "error"

            return Resp()

        async def rest_get(self, *_args: Any, **_kwargs: Any) -> Any:
            raise AssertionError("REST should not run when project sync fails early")

    service = GitHubSyncService(
        client=FakeClient(),  # type: ignore[arg-type]
        registry=empty_principal_registry(),
        config=SyncConfig(
            project_owner="Mhaizza",
            project_number=4,
            self_owner="Mhaizza",
            self_repo="ai-space-colony-sim",
        ),
        token_for_redaction="secret-token",
    )
    session = FakeSession()
    # Patch _get_or_create_state to avoid DB
    state_box: dict[str, Any] = {}

    async def fake_state(_session: Any) -> Any:
        class State:
            status = "idle"
            last_started_at = None
            last_finished_at = None
            last_success_at = None
            last_error = None
            consecutive_failures = 0

        state = State()
        state_box["state"] = state
        return state

    monkeypatch.setattr(service, "_get_or_create_state", fake_state)
    result = await service.run(session)  # type: ignore[arg-type]
    assert isinstance(result, SyncResult)
    assert result.partial is True
    assert result.ok is False
    assert result.errors
    # No tombstones inferred — FakeSession never received tombstone updates.
    # (Scoped to projection records: McSyncAudit also has a `tombstoned` field,
    # but there it's an unrelated int counter, not the projection's bool flag.)
    projection_rows = [obj for obj in session.added if isinstance(obj, McProjectionRecord)]
    assert all(row.tombstoned is False for row in projection_rows)


class _FlakyTransport:
    """Transport stub that raises a scripted sequence before responding."""

    def __init__(self, failures: list[Exception], response: httpx.Response) -> None:
        self._failures = list(failures)
        self._response = response
        self.calls = 0

    async def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        self.calls += 1
        if self._failures:
            raise self._failures.pop(0)
        return self._response

    async def aclose(self) -> None:
        return None


def _ok_response(status_code: int = 200) -> httpx.Response:
    return httpx.Response(
        status_code,
        json={"ok": True},
        request=httpx.Request("GET", "https://api.github.com/rate_limit"),
    )


@pytest.mark.asyncio
async def test_rest_get_retries_after_server_disconnect() -> None:
    """A stale keep-alive drop mid-sync must not surface as a sync failure."""
    transport = _FlakyTransport(
        [httpx.RemoteProtocolError("Server disconnected without sending a response.")],
        _ok_response(),
    )
    client = GitHubReadClient(token="test-token", transport=transport, sleep=_no_sleep)

    result = await client.rest_get("/rate_limit")

    assert result.status_code == 200
    assert transport.calls == 2


@pytest.mark.asyncio
async def test_graphql_retries_after_server_disconnect() -> None:
    """The GraphQL POST is guarded read-only, so replaying it is safe."""
    transport = _FlakyTransport(
        [httpx.RemoteProtocolError("Server disconnected without sending a response.")],
        _ok_response(),
    )
    client = GitHubReadClient(token="test-token", transport=transport, sleep=_no_sleep)

    result = await client.graphql("query { viewer { login } }")

    assert result.status_code == 200
    assert transport.calls == 2


@pytest.mark.asyncio
async def test_transport_error_reraised_after_retries_exhausted() -> None:
    """Fail closed: an unrecoverable transport fault still reaches the sync state."""
    boom = httpx.ConnectError("connection refused")
    transport = _FlakyTransport([boom, boom, boom, boom], _ok_response())
    client = GitHubReadClient(
        token="test-token", transport=transport, max_retries=2, sleep=_no_sleep
    )

    with pytest.raises(httpx.ConnectError):
        await client.rest_get("/rate_limit")

    assert transport.calls == 3  # initial attempt + 2 retries


@pytest.mark.asyncio
async def test_http_status_errors_are_not_retried() -> None:
    """403/429 handling belongs to sync's partial-read logic, not the transport."""
    transport = _FlakyTransport([], _ok_response(403))
    client = GitHubReadClient(token="test-token", transport=transport, sleep=_no_sleep)

    result = await client.rest_get("/rate_limit")

    assert result.status_code == 403
    assert transport.calls == 1

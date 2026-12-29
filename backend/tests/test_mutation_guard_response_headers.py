# ruff: noqa: INP001
"""Guard rejections must stay readable by the browser and must not loosen the guard.

`app.main` enables CORS only when `CORS_ORIGINS` is set, and the shared test app is
built without it. These tests execute `app/main.py` a second time, under a private
module name and with an allowed origin, so they exercise the real middleware stack.
"""

from __future__ import annotations

import importlib.util
import re
from collections.abc import AsyncIterator, Iterator
from types import ModuleType
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.core.auth import AuthContext, get_auth_context
from app.core.config import settings
from app.core.error_handling import REQUEST_ID_HEADER
from app.core.mutation_guard import (
    MUTATIONS_DISABLED_CODE,
    MUTATIONS_DISABLED_MESSAGE,
    _is_allowlisted,
    inventory_mutating_routes,
)
from app.db.session import get_session
from app.models.users import User

ALLOWED_ORIGIN = "http://localhost:3000"
UNKNOWN_ORIGIN = "https://evil.example"
ME = "/api/v1/users/me"
SAVE_BODY = {"name": "Boss", "preferred_name": "Boss", "timezone": "Asia/Bangkok"}
GUARD_BODY = {
    "detail": {"code": MUTATIONS_DISABLED_CODE, "message": MUTATIONS_DISABLED_MESSAGE},
    "code": MUTATIONS_DISABLED_CODE,
    "retryable": False,
}
SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "strict-origin-when-cross-origin",
}
VALID_TOKEN_HEADERS = {"Authorization": f"Bearer {settings.local_auth_token}"}


@pytest.fixture(scope="module")
def cors_main() -> Iterator[ModuleType]:
    """A private copy of `app.main` whose app allows exactly one browser origin."""
    spec = importlib.util.spec_from_file_location("_main_with_cors", main_module.__file__)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    with pytest.MonkeyPatch.context() as patcher:
        patcher.setattr(settings, "cors_origins", ALLOWED_ORIGIN)
        spec.loader.exec_module(module)
    yield module


@pytest.fixture
def client(cors_main: ModuleType) -> Iterator[TestClient]:
    """HTTP client whose app fails the test if any request opens a DB session."""

    async def _no_db() -> AsyncIterator[None]:
        raise AssertionError("request reached the database")
        yield  # pragma: no cover

    overrides = cors_main.app.dependency_overrides
    overrides[get_session] = _no_db
    try:
        yield TestClient(cors_main.app)
    finally:
        overrides.clear()


def _assert_security_headers(headers: dict[str, str]) -> None:
    for name, value in SECURITY_HEADERS.items():
        assert headers.get(name) == value, name


@pytest.mark.parametrize("method", ["PATCH", "DELETE", "POST", "PUT"])
def test_guard_rejection_is_readable_from_the_allowed_origin(
    client: TestClient, method: str
) -> None:
    response = client.request(
        method,
        ME,
        json=SAVE_BODY,
        headers={**VALID_TOKEN_HEADERS, "Origin": ALLOWED_ORIGIN},
    )

    assert response.status_code == 405
    assert response.json() == GUARD_BODY
    assert response.headers["allow"] == "GET, HEAD, OPTIONS"
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    assert "origin" in response.headers["vary"].lower()
    _assert_security_headers(dict(response.headers))


@pytest.mark.parametrize("origin", [UNKNOWN_ORIGIN, "null", "http://localhost:3000.evil.example"])
@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
def test_guard_rejection_is_not_shared_with_other_origins(
    client: TestClient, method: str, origin: str
) -> None:
    response = client.request(method, ME, json=SAVE_BODY, headers={"Origin": origin})

    assert response.status_code == 405
    assert response.json() == GUARD_BODY
    assert "access-control-allow-origin" not in response.headers
    _assert_security_headers(dict(response.headers))


@pytest.mark.parametrize(
    "auth_headers",
    [
        {},
        {"Authorization": "Bearer wrong-token"},
        {"X-Agent-Token": "agent-token"},
        VALID_TOKEN_HEADERS,
    ],
    ids=["anonymous", "wrong-token", "agent", "local-user"],
)
@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
def test_profile_mutations_stay_blocked_for_every_caller(
    client: TestClient, method: str, auth_headers: dict[str, str]
) -> None:
    response = client.request(
        method, ME, json=SAVE_BODY, headers={**auth_headers, "Origin": ALLOWED_ORIGIN}
    )

    assert response.status_code == 405
    assert response.json() == GUARD_BODY


@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
def test_guard_rejection_keeps_the_caller_request_id(client: TestClient, method: str) -> None:
    supplied = client.request(method, ME, headers={REQUEST_ID_HEADER: "req-from-caller"})
    generated = client.request(method, ME)

    assert supplied.headers[REQUEST_ID_HEADER] == "req-from-caller"
    assert re.fullmatch(r"[0-9a-f]{32}", generated.headers[REQUEST_ID_HEADER])


def test_preflight_answers_only_the_allowed_origin(client: TestClient) -> None:
    preflight = {
        "Access-Control-Request-Method": "PATCH",
        "Access-Control-Request-Headers": "authorization,content-type",
    }
    allowed = client.options(ME, headers={**preflight, "Origin": ALLOWED_ORIGIN})
    unknown = client.options(ME, headers={**preflight, "Origin": UNKNOWN_ORIGIN})

    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    assert unknown.status_code == 400
    assert "access-control-allow-origin" not in unknown.headers
    for response in (allowed, unknown):
        _assert_security_headers(dict(response.headers))
        assert response.headers[REQUEST_ID_HEADER]


@pytest.mark.parametrize(
    "auth_headers", [{}, {"X-Agent-Token": "agent-token"}], ids=["anonymous", "agent"]
)
def test_profile_read_still_requires_a_user(
    cors_main: ModuleType, client: TestClient, auth_headers: dict[str, str]
) -> None:
    async def _session_unused() -> AsyncIterator[None]:
        yield None

    cors_main.app.dependency_overrides[get_session] = _session_unused
    response = client.get(ME, headers={**auth_headers, "Origin": ALLOWED_ORIGIN})

    assert response.status_code == 401
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN


def test_profile_read_still_works_for_the_signed_in_user(
    cors_main: ModuleType, client: TestClient
) -> None:
    user = User(id=uuid4(), clerk_user_id="local-auth-user", name="Local User")
    cors_main.app.dependency_overrides[get_auth_context] = lambda: AuthContext(
        actor_type="user", user=user
    )

    response = client.get(ME, headers={"Origin": ALLOWED_ORIGIN})

    assert response.status_code == 200
    assert response.json()["timezone"] is None
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    _assert_security_headers(dict(response.headers))


def test_every_blocked_route_is_readable_and_the_allowlist_is_unchanged(
    cors_main: ModuleType, client: TestClient
) -> None:
    allowed: list[tuple[str, str]] = []
    for method, template in inventory_mutating_routes(cors_main.app):
        path = re.sub(r"\{[^}]+\}", "00000000-0000-0000-0000-000000000000", template)
        if _is_allowlisted(method, path):
            allowed.append((method, template))
            continue
        response = client.request(method, path, headers={"Origin": ALLOWED_ORIGIN})
        assert response.status_code == 405, (method, template)
        assert response.json() == GUARD_BODY, (method, template)
        assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN

    assert allowed == [
        ("POST", "/api/v1/mission/approvals"),
        ("POST", "/api/v1/mission/approvals/{request_id}/decisions"),
        ("POST", "/api/v1/mission/approvals/{request_id}/supersede"),
        ("POST", "/api/v1/mission/refresh"),
    ]


def test_cors_disabled_app_shares_no_guard_rejection() -> None:
    response = TestClient(main_module.app).patch(ME, headers={"Origin": ALLOWED_ORIGIN})

    assert response.status_code == 405
    assert "access-control-allow-origin" not in response.headers
    _assert_security_headers(dict(response.headers))

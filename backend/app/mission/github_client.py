"""Read-only GitHub REST + Projects GraphQL client (no mutations)."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Final, Protocol

import httpx

from app.mission.redaction import redact_secrets
from app.mission.types import REQUIRED_OAUTH_SCOPES

_MUTATION_OP_RE = re.compile(r"(?i)(?:^|[\s{])mutation\b")

GITHUB_API_BASE: Final[str] = "https://api.github.com"
GITHUB_GRAPHQL_URL: Final[str] = "https://api.github.com/graphql"

# Closed allowlist of read-only REST path prefixes.
ALLOWED_REST_PREFIXES: Final[tuple[str, ...]] = (
    "/user",
    "/repos/",
    "/rate_limit",
)

FORBIDDEN_METHODS: Final[frozenset[str]] = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# Transport-level retry. A keep-alive connection GitHub closes while idle
# surfaces on reuse as httpx.RemoteProtocolError ("Server disconnected without
# sending a response.") and would otherwise abort a whole sync run. Retrying is
# safe for every request this client makes: REST is GET-only, and the GraphQL
# POST is guarded read-only by _MUTATION_OP_RE, so replaying it has no effect
# beyond re-reading. HTTP status codes are never retried here -- 403/429 and
# friends belong to the caller's partial-read handling.
DEFAULT_MAX_RETRIES: Final[int] = 2
DEFAULT_RETRY_BACKOFF_SECONDS: Final[float] = 0.5


class GitHubTransport(Protocol):
    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json: Any = None,
        params: dict[str, str | int] | None = None,
    ) -> httpx.Response: ...

    async def aclose(self) -> None: ...


@dataclass(frozen=True, slots=True)
class GitHubResponse:
    status_code: int
    headers: dict[str, str]
    json_body: Any
    text: str


class GitHubReadClient:
    """Server-only read client. Rejects mutating HTTP methods."""

    def __init__(
        self,
        *,
        token: str,
        transport: httpx.AsyncClient | None = None,
        api_base: str = GITHUB_API_BASE,
        graphql_url: str = GITHUB_GRAPHQL_URL,
        max_retries: int = DEFAULT_MAX_RETRIES,
        retry_backoff_seconds: float = DEFAULT_RETRY_BACKOFF_SECONDS,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if max_retries < 0:
            raise ValueError("max_retries must be non-negative")
        self._token = token
        self._max_retries = max_retries
        self._retry_backoff_seconds = retry_backoff_seconds
        self._sleep = sleep
        self._owns_transport = transport is None
        self._transport = transport or httpx.AsyncClient(
            base_url=api_base,
            timeout=httpx.Timeout(30.0),
            headers=self._default_headers(),
        )
        self._api_base = api_base.rstrip("/")
        self._graphql_url = graphql_url

    def _default_headers(self) -> dict[str, str]:
        return {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self._token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "ai-space-colony-mission-control-slice3",
        }

    async def aclose(self) -> None:
        if self._owns_transport:
            await self._transport.aclose()

    async def rest_get(
        self,
        path: str,
        *,
        params: dict[str, str | int] | None = None,
    ) -> GitHubResponse:
        if not path.startswith("/"):
            raise ValueError("REST path must start with '/'")
        if not any(path == p or path.startswith(p) for p in ALLOWED_REST_PREFIXES):
            raise ValueError(f"REST path not on read allowlist: {path}")
        response = await self._request_with_retry(
            "GET",
            path if self._owns_transport else f"{self._api_base}{path}",
            params=params,
        )
        return self._wrap(response)

    async def graphql(self, query: str, variables: dict[str, Any] | None = None) -> GitHubResponse:
        # GraphQL endpoint is POST but queries must be read-only (no mutation operation).
        if _MUTATION_OP_RE.search(query) is not None:
            raise ValueError("GitHub GraphQL mutations are forbidden")
        response = await self._request_with_retry(
            "POST",
            self._graphql_url if not self._owns_transport else "/graphql",
            json={"query": query, "variables": variables or {}},
        )
        return self._wrap(response)

    async def _request_with_retry(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, str | int] | None = None,
        json: Any = None,
    ) -> httpx.Response:
        """Issue a request, retrying transport faults with linear backoff.

        Only httpx.TransportError (connection resets, stale keep-alive drops,
        socket timeouts) is retried. Anything else -- including every HTTP
        status -- is returned or raised unchanged, and an exhausted retry
        budget re-raises the original error so the sync state still fails
        closed.
        """
        attempt = 0
        while True:
            try:
                return await self._transport.request(
                    method,
                    url,
                    params=params,
                    json=json,
                    headers=self._default_headers(),
                )
            except httpx.TransportError:
                if attempt >= self._max_retries:
                    raise
                await self._sleep(self._retry_backoff_seconds * (attempt + 1))
                attempt += 1

    def _wrap(self, response: httpx.Response) -> GitHubResponse:
        try:
            body: Any = response.json()
        except ValueError:
            body = None
        headers = {k.lower(): v for k, v in response.headers.items()}
        text = redact_secrets(response.text, secrets=[self._token])
        return GitHubResponse(
            status_code=response.status_code,
            headers=headers,
            json_body=body,
            text=text,
        )


def normalize_oauth_scopes(header_value: str | None) -> frozenset[str]:
    if not header_value:
        return frozenset()
    parts = [p.strip().lower() for p in header_value.split(",")]
    return frozenset(p for p in parts if p)


def verify_exact_read_project_scope(oauth_scopes_header: str | None) -> None:
    """Fail closed unless X-OAuth-Scopes normalizes to exactly {read:project}."""
    scopes = normalize_oauth_scopes(oauth_scopes_header)
    if scopes != REQUIRED_OAUTH_SCOPES:
        raise RuntimeError(
            "Fail-closed: GitHub token X-OAuth-Scopes must equal exactly "
            f"{sorted(REQUIRED_OAUTH_SCOPES)}; got {sorted(scopes)}"
        )


# Project items query (read-only).
PROJECT_ITEMS_QUERY = """
query($login: String!, $number: Int!, $after: String) {
  user(login: $login) {
    projectV2(number: $number) {
      id
      title
      items(first: 50, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id
          updatedAt
          content {
            __typename
            ... on Issue {
              id
              number
              title
              url
              updatedAt
              repository { id nameWithOwner }
            }
            ... on PullRequest {
              id
              number
              title
              url
              updatedAt
              headRefOid
              repository { id nameWithOwner }
            }
          }
        }
      }
    }
  }
}
"""

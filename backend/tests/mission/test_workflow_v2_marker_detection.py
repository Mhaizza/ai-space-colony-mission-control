"""V2 records are detected by their HTML-comment opener, never by prose mentions."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.mission.principal_registry import empty_principal_registry
from app.mission.read_service import get_workflow_summary
from app.mission.sync import GitHubSyncService, SyncConfig, SyncResult
from app.mission.types import QuarantineReason, SourceType
from app.mission.workflow_record import has_workflow_v2_marker
from app.models.mc_projection import McProjectionRecord, McQuarantine
from tests.mission.test_read_service import VALID_START_TASK, SequentialSession
from tests.mission.test_workflow_read_policy import grant, policy
from tests.mission.test_workflow_v2_read_validation import observation
from tests.mission.test_workflow_v2_sync import fixture_engine, transport

PROSE_MENTIONS = [
    "We plan to move to ai-workflow-record:v2 next sprint.",
    "The `ai-workflow-record:v2` contract is documented in the spec.",
    "> Quoting the docs: the tag is ai-workflow-record:v2 with a signature.",
    '```\nai-workflow-record:v2 {"payload": {}}\n```',
    "Escaped in HTML: &lt;!-- ai-workflow-record:v2 {} --&gt;",
]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        *((body, False) for body in PROSE_MENTIONS),
        ("<!-- ai-workflow-record:v2 {} -->", True),
        ("<!--ai-workflow-record:v2{}-->", True),
        ("<!--\n  ai-workflow-record:v2\n  {} -->", True),
        ("Text before.\n<!-- ai-workflow-record:v2 {unfinished", True),
        ("<!-- ai-workflow-record:v20 {} -->", False),
        ("<!-- ai-workflow-record:v1 {} -->", False),
    ],
)
def test_has_workflow_v2_marker(body: str, expected: bool) -> None:
    assert has_workflow_v2_marker(body) is expected


def service(workflow_read_policy=None, client=None) -> GitHubSyncService:
    return GitHubSyncService(
        client=client,  # type: ignore[arg-type]
        registry=empty_principal_registry(),
        config=SyncConfig("owner", 1, "owner", "repo"),
        token_for_redaction="fixture",
        workflow_read_policy=workflow_read_policy,
        workflow_mission_id=grant().mission_id if workflow_read_policy else None,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("body", PROSE_MENTIONS)
async def test_prose_mention_is_not_quarantined_or_listed(body: str, enabled: bool) -> None:
    """Default-disabled and enabled sync both ignore comments that only talk about v2."""
    engine = await fixture_engine()
    sessions = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    p = policy(grant()) if enabled else None
    async with sessions() as session:
        sync = service(p, transport(observation(body=body)))
        result = await sync.run(session)
        assert result.ok, result.errors
        assert result.quarantined == 0
        assert (await session.exec(select(McQuarantine))).all() == []
        row = (
            await session.exec(
                select(McProjectionRecord).where(
                    McProjectionRecord.source_type == SourceType.GITHUB_ISSUE_COMMENT.value
                )
            )
        ).one()
        assert "_workflow_v2" not in row.payload
        summary = await get_workflow_summary(session, workflow_read_policy=p)
        assert summary.records_total == 0
    await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        None,  # A real signed v2 marker from the fixture.
        "<!-- ai-workflow-record:v2 {unfinished",
        "Status update.\n<!-- ai-workflow-record:v2 {not json} -->",
    ],
)
async def test_real_v2_marker_is_rejected_while_disabled(body: str | None) -> None:
    """Disabled by default: real and malformed v2 markers stay visible as rejected."""
    engine = await fixture_engine()
    sessions = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    source = observation() if body is None else observation(body=body)
    async with sessions() as session:
        result = await service(None, transport(source)).run(session)
        assert result.ok, result.errors
        assert result.quarantined == 1
        assert result.effective_assignments == {}
        rows = (await session.exec(select(McQuarantine))).all()
        assert [r.reason_code for r in rows] == [QuarantineReason.WORKFLOW_V2_DISABLED.value]
        summary = await get_workflow_summary(session)
        assert summary.records_total == 1
        assert not summary.records[0].parsed_ok
    await engine.dispose()


def v1_comment(body: str) -> McProjectionRecord:
    return McProjectionRecord(
        source_type=SourceType.GITHUB_ISSUE_COMMENT.value,
        source_id="C1",
        payload={
            "body": body,
            "id": 1,
            "user": {"login": "shared-account"},
            "_parent_number": 148,
            "created_at": "2026-09-01T00:00:00Z",
            "updated_at": "2026-09-01T00:00:00Z",
        },
    )


async def derive_v1(comment: McProjectionRecord) -> SyncResult:
    class DerivationSession(SequentialSession):
        def __init__(self) -> None:
            super().__init__([[], [], [comment]])

        def add(self, row: McQuarantine) -> None:
            pass

    result = SyncResult(ok=True, partial=False)
    await service()._derive_workflow_state(DerivationSession(), result)  # type: ignore[arg-type]
    return result


@pytest.mark.asyncio
async def test_v1_record_that_mentions_v2_in_prose_stays_v1() -> None:
    """A v2 mention in prose must not hide a v1 record from the v1 read and sync paths."""
    body = VALID_START_TASK + "\n\nNext we move this card to `ai-workflow-record:v2`."
    summary = await get_workflow_summary(
        SequentialSession([[], [], [], [v1_comment(body)]])  # type: ignore[arg-type]
    )
    assert summary.records_total == 1
    assert summary.records[0].parsed_ok
    assert summary.records[0].card == 148

    malformed = "<!-- ai-workflow-record:v1 {bad json} -->\nSee ai-workflow-record:v2 notes."
    assert (await derive_v1(v1_comment(malformed))).quarantined == 1


@pytest.mark.asyncio
async def test_v1_and_real_v2_marker_never_fall_back_to_v1() -> None:
    """Mixed-version comments are still kept out of the v1 path."""
    body = "<!-- ai-workflow-record:v1 {bad json} -->\n<!-- ai-workflow-record:v2 {} -->"
    assert (await derive_v1(v1_comment(body))).quarantined == 0
    summary = await get_workflow_summary(
        SequentialSession([[], [], [], [v1_comment(VALID_START_TASK + body)]])  # type: ignore[arg-type]
    )
    assert summary.records_total == 1
    assert not summary.records[0].parsed_ok

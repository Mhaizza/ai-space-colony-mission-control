"""Native adapter tests use scripted transport and an isolated database only."""

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.mission.principal_registry import empty_principal_registry
from app.mission.read_service import get_workflow_summary
from app.mission.reconciliation import PartitionReconciler
from app.mission.sync import GitHubSyncService, SyncConfig, SyncResult
from app.mission.types import SourceType
from app.models.mc_projection import McProjectionRecord, McQuarantine, McSyncState
from tests.mission.test_reconciliation import FakeClient, FakeResp
from tests.mission.test_workflow_read_policy import grant, policy
from tests.mission.test_workflow_v2_read_validation import observation


@pytest.mark.asyncio
@pytest.mark.parametrize("fail_old", [False, True])
async def test_older_sync_cannot_publish_over_newer_generation(fail_old):
    import asyncio

    engine = await fixture_engine()
    sessions = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    a_started, b_started, release_a, release_b = [asyncio.Event() for _ in range(4)]

    def service(started, release):
        fixture = transport(observation())

        class PausedClient:
            async def graphql(self, query, variables=None):
                started.set()
                await release.wait()
                return fixture._graphql(query, variables or {})

            async def rest_get(self, path, *, params=None):
                return fixture._rest(path, params or {})

        return GitHubSyncService(
            client=PausedClient(),
            registry=empty_principal_registry(),
            config=SyncConfig("owner", 1, "owner", "repo"),
            token_for_redaction="fixture",
            workflow_read_policy=policy(grant()),
            workflow_mission_id=grant().mission_id,
        )

    a, b = service(a_started, release_a), service(b_started, release_b)
    if fail_old:

        async def fail(*args, **kwargs):
            raise RuntimeError("old fixture failure")

        a._derive_workflow_state = fail
    async with sessions() as sa, sessions() as sb:
        task_a = asyncio.create_task(a.run(sa))
        await asyncio.wait_for(a_started.wait(), 5)
        task_b = asyncio.create_task(b.run(sb))
        await asyncio.wait_for(b_started.wait(), 5)
        async with sessions() as observer:
            state = (await observer.exec(select(McSyncState))).one()
            generation_b = state.meta["workflow_v2"]["generation_id"]
        try:
            release_a.set()
            result_a = await asyncio.wait_for(task_a, 10)
            assert not result_a.ok
            async with sessions() as observer:
                state = (await observer.exec(select(McSyncState))).one()
                assert state.meta["workflow_v2"]["generation_id"] == generation_b
                assert not state.meta["workflow_v2"]["complete"]
                assert state.status == "running"
                summary = await get_workflow_summary(observer, workflow_read_policy=policy(grant()))
                assert not any(r.parsed_ok for r in summary.records)
            assert not task_b.done()
        finally:
            release_b.set()
            result_b = await asyncio.wait_for(task_b, 10)
            assert result_b.ok, result_b.errors
    await engine.dispose()


@pytest.mark.asyncio
async def test_two_repositories_same_card_never_silently_choose_assignment():
    from uuid import UUID

    a = observation()
    b = observation(2, actor=8, signed_repo_id=99, repo_id=99)

    def graphql(query, variables):
        nodes = [
            {
                "id": f"P{i}",
                "content": {
                    "__typename": "Issue",
                    "id": f"I{i}",
                    "number": 163,
                    "repository": {"nameWithOwner": f"owner/{name}"},
                },
            }
            for i, name in [(1, "repo"), (2, "control")]
        ]
        return FakeResp(
            200,
            {
                "data": {
                    "user": {
                        "projectV2": {"items": {"nodes": nodes, "pageInfo": {"hasNextPage": False}}}
                    }
                }
            },
        )

    def rest(path, params):
        for i, name, source in [(1, "repo", a), (2, "control", b)]:
            root = f"/repos/owner/{name}"
            if path == root:
                return FakeResp(200, {"id": source.repo_id})
            if path == root + "/issues/163":
                return FakeResp(200, {"node_id": f"I{i}", "number": 163})
            if path == root + "/issues/163/comments":
                return FakeResp(
                    200,
                    [
                        dict(
                            id=source.comment_id,
                            node_id=source.source_id,
                            body=source.body,
                            user={"id": 123},
                            created_at=source.created_at.isoformat(),
                            updated_at=source.updated_at.isoformat(),
                        )
                    ],
                )
        raise AssertionError(path)

    engine = await fixture_engine()
    sessions = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with sessions() as session:
        p = policy(
            grant(), grant(actor_id=UUID("00000000-0000-4000-8000-000000000008"), repo_id=99)
        )
        service = GitHubSyncService(
            client=FakeClient(rest_handler=rest, graphql_handler=graphql),
            registry=empty_principal_registry(),
            config=SyncConfig("owner", 1, "owner", "repo", "owner", "control", True),
            token_for_redaction="fixture",
            workflow_read_policy=p,
            workflow_mission_id=grant().mission_id,
        )
        result = await service.run(session)
        assert result.ok, result.errors
        assert 163 not in result.effective_assignments
        summary = await get_workflow_summary(session, workflow_read_policy=p)
        assert len(summary.records) == 2 and not any(r.parsed_ok for r in summary.records)
    await engine.dispose()


def transport(source, *, partial=False):
    def rest(path, params):
        if path == "/repos/owner/repo":
            return FakeResp(200, {"id": 1291594730})
        if path == "/repos/owner/repo/issues/163":
            return FakeResp(200, {"id": 163, "node_id": "I163", "number": 163})
        if path == "/repos/owner/repo/issues/163/comments":
            if partial:
                return FakeResp(503, {})
            return FakeResp(
                200,
                [
                    dict(
                        id=source.comment_id,
                        node_id=source.source_id,
                        body=source.body,
                        user={"id": 123, "login": "Mhaizza"},
                        created_at=source.created_at.isoformat(),
                        updated_at=source.updated_at.isoformat(),
                        _workflow_v2={"status": "accepted"},
                    )
                ],
            )
        raise AssertionError(path)

    def graphql(query, variables):
        return FakeResp(
            200,
            {
                "data": {
                    "user": {
                        "projectV2": {
                            "items": {
                                "nodes": [
                                    {
                                        "id": "P1",
                                        "content": {
                                            "__typename": "Issue",
                                            "id": "I163",
                                            "number": 163,
                                            "title": "Fixture",
                                            "repository": {"nameWithOwner": "owner/repo"},
                                        },
                                    }
                                ],
                                "pageInfo": {"hasNextPage": False},
                            }
                        }
                    }
                }
            },
        )

    return FakeClient(rest_handler=rest, graphql_handler=graphql)


async def fixture_engine():
    from app.models.mc_sync_audit import McSyncAudit

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(
            lambda c: SQLModel.metadata.create_all(
                c,
                tables=[
                    McProjectionRecord.__table__,
                    McQuarantine.__table__,
                    McSyncState.__table__,
                    McSyncAudit.__table__,
                ],
            )
        )
    return engine


@pytest.mark.asyncio
async def test_full_snapshot_rebuild_repeat_and_partial_sync():
    expected = None
    for rebuild in range(2):
        engine = await fixture_engine()
        sessions = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with sessions() as session:
            source = observation()
            service = GitHubSyncService(
                client=transport(source),
                registry=empty_principal_registry(),
                config=SyncConfig("owner", 1, "owner", "repo"),
                token_for_redaction="fixture",
                workflow_read_policy=policy(grant()),
                workflow_mission_id=grant().mission_id,
            )
            for repeat in range(2):
                result = await service.run(session)
                assert result.ok, result.errors
                assert (
                    result.effective_assignments[163]["actor_id"]
                    == "00000000-0000-4000-8000-000000000003"
                )
                summary = await get_workflow_summary(session, workflow_read_policy=policy(grant()))
                assert summary.records[0].parsed_ok
                assert summary.records[0].card == 163
                normalized = summary.model_dump(exclude={"cards"})
                if expected is None:
                    expected = normalized
                assert normalized == expected
            service._client = transport(source, partial=True)
            result = await service.run(session)
            assert result.partial
            summary = await get_workflow_summary(session, workflow_read_policy=policy(grant()))
            assert not summary.records[0].parsed_ok
            assert summary.records[0].card is None
            rows = (
                await session.exec(
                    select(McProjectionRecord).where(
                        McProjectionRecord.source_type == SourceType.GITHUB_ISSUE_COMMENT.value
                    )
                )
            ).all()
            assert len(rows) == 1 and not rows[0].tombstoned
        await engine.dispose()


@pytest.mark.asyncio
async def test_post_derivation_error_invalidates_completeness(monkeypatch):
    from app.mission import audit

    original = audit.write_sync_audit
    calls = 0

    async def interrupted(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("fixture interruption")
        return await original(*args, **kwargs)

    monkeypatch.setattr(audit, "write_sync_audit", interrupted)
    engine = await fixture_engine()
    sessions = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with sessions() as session:
        service = GitHubSyncService(
            client=transport(observation()),
            registry=empty_principal_registry(),
            config=SyncConfig("owner", 1, "owner", "repo"),
            token_for_redaction="fixture",
            workflow_read_policy=policy(grant()),
            workflow_mission_id=grant().mission_id,
        )
        result = await service.run(session)
        assert not result.ok
        summary = await get_workflow_summary(session, workflow_read_policy=policy(grant()))
        assert not summary.records[0].parsed_ok
        state = (await session.exec(select(McSyncState))).one()
        assert not state.meta["workflow_v2"]["complete"]
    await engine.dispose()


@pytest.mark.asyncio
async def test_configured_second_repository_uses_its_own_issue_endpoint():
    source = observation()
    fixture = transport(source)

    def graphql(query, variables):
        response = fixture._graphql(query, variables)
        response.json_body["data"]["user"]["projectV2"]["items"]["nodes"][0]["content"][
            "repository"
        ]["nameWithOwner"] = "owner/control"
        return response

    def rest(path, params):
        if path == "/repos/owner/repo":
            return FakeResp(200, {"id": 99})
        assert path.startswith("/repos/owner/control"), path
        return fixture._rest(path.replace("/repos/owner/control", "/repos/owner/repo"), params)

    client = FakeClient(rest_handler=rest, graphql_handler=graphql)
    engine = await fixture_engine()
    sessions = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with sessions() as session:
        service = GitHubSyncService(
            client=client,
            registry=empty_principal_registry(),
            config=SyncConfig("owner", 1, "owner", "repo", "owner", "control", True),
            token_for_redaction="fixture",
            workflow_read_policy=policy(grant()),
            workflow_mission_id=grant().mission_id,
        )
        result = await service.run(session)
        assert result.ok, result.errors
        assert result.effective_assignments[163]["actor_id"] == str(grant().actor_id)
    await engine.dispose()


@pytest.mark.asyncio
async def test_remote_annotation_removed_on_upsert():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(
            lambda c: SQLModel.metadata.create_all(c, tables=[McProjectionRecord.__table__])
        )
    sessions = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with sessions() as session:
        service = GitHubSyncService(
            client=FakeClient(),
            registry=empty_principal_registry(),
            config=SyncConfig("owner", 1, "owner", "repo"),
            token_for_redaction="fixture",
            workflow_read_policy=policy(grant()),
            workflow_mission_id=grant().mission_id,
        )
        await service._upsert_projection(
            session,
            source_type=SourceType.GITHUB_ISSUE_COMMENT,
            source_id="C1",
            source_url=None,
            source_updated_at=None,
            partition_key="p",
            payload={"body": "hello", "_workflow_v2": {"status": "accepted"}},
            result=SyncResult(True, False),
            reconciler=PartitionReconciler(),
        )
        await session.commit()
        row = (await session.exec(select(McProjectionRecord))).one()
        assert "_workflow_v2" not in row.payload
    await engine.dispose()

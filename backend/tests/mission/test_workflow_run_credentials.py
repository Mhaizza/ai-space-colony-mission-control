"""Run credentials use temporary DB state only, never deployment secrets."""

import importlib
from datetime import UTC, datetime, timedelta, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import delete
from sqlmodel import select

from app.core.auth_mode import AuthMode
from app.core.config import settings
from app.models.mc_approval import McPrincipal, McPrincipalRole

from .test_principal_resolver import _auth, _in_memory_session, _user

NOW = datetime(2026, 9, 26, 10, tzinfo=UTC)


def api():
    return importlib.import_module("app.mission.workflow_run_credentials")


async def seed(session):
    boss = McPrincipal(
        principal_type="human",
        display_name="Boss",
        trust_level="trusted",
        enabled=True,
        external_provider="clerk",
        external_subject="user_boss",
    )
    worker = McPrincipal(
        principal_type="ai", display_name="Worker", trust_level="standard", enabled=True
    )
    session.add_all([boss, worker])
    await session.flush()
    session.add_all(
        [
            McPrincipalRole(principal_id=boss.id, role_slug="human-owner"),
            McPrincipalRole(principal_id=worker.id, role_slug="gameplay-engineer"),
        ]
    )
    await session.commit()
    return boss, worker


def request(worker, **changes):
    values = dict(
        principal_id=worker.id,
        actor_class="worker",
        run_id=uuid4(),
        mission_id=uuid4(),
        repo_id=1291594730,
        card=163,
        worker_slug="cursor",
        role_slug="gameplay-engineer",
        allowed_record_types=frozenset({"start_task"}),
    )
    values.update(changes)
    return api().RunGrantRequest(**values)


@pytest.mark.asyncio
async def test_issue_authenticate_hash_redaction_and_roundtrip(monkeypatch):
    service = api()
    monkeypatch.setattr(settings, "auth_mode", AuthMode.CLERK)
    async with _in_memory_session() as session:
        boss, worker = await seed(session)
        grant_request = request(worker)
        issued = await service.issue_run_credential(
            _auth(_user("user_boss")), grant_request, session, now=NOW
        )
        assert issued.token not in repr(issued)
        assert issued.expires_at == NOW + timedelta(seconds=900)
        await session.commit()
        session.expunge_all()
        grant = await session.get(service.McWorkflowRunGrant, issued.grant_id)
        assert grant.secret_digest != issued.token.split(".")[-1]
        assert len(grant.secret_digest) == 64
        actor = await service.authenticate_run_credential(issued.token, session, now=NOW)
        assert actor.actor_id == worker.id and actor.run_id == grant_request.run_id
        assert actor.mission_id == grant_request.mission_id and actor.card == 163


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case,code",
    [
        ("expired", "credential_expired"),
        ("before", "credential_expired"),
        ("revoked", "credential_revoked"),
        ("tampered", "invalid_credential"),
        ("unknown", "invalid_credential"),
        ("malformed", "invalid_credential"),
        ("disabled", "principal_disabled"),
        ("issuer_disabled", "principal_disabled"),
        ("role_removed", "principal_not_authorized"),
        ("issuer_role_removed", "principal_not_authorized"),
        ("issuer_untrusted", "principal_not_authorized"),
    ],
)
async def test_credential_denials_persist_across_sessions(case, code, monkeypatch):
    service = api()
    monkeypatch.setattr(settings, "auth_mode", AuthMode.CLERK)
    async with _in_memory_session() as session:
        boss, worker = await seed(session)
        issued = await service.issue_run_credential(
            _auth(_user("user_boss")), request(worker), session, now=NOW
        )
        token, when = issued.token, NOW
        if case == "expired":
            when = issued.expires_at
        if case == "before":
            when = NOW - timedelta(seconds=1)
        if case == "revoked":
            await service.revoke_run_credential(
                _auth(_user("user_boss")), issued.grant_id, session, now=NOW
            )
            await service.revoke_run_credential(
                _auth(_user("user_boss")), issued.grant_id, session, now=NOW + timedelta(seconds=1)
            )
        if case == "tampered":
            token = token[:-1] + ("1" if token[-1] == "0" else "0")
        if case == "unknown":
            token = "mc-run-v1." + str(uuid4()) + "." + "a" * 64
        if case == "malformed":
            token = "untrusted-token-material"
        if case in {"disabled", "issuer_disabled", "issuer_untrusted"}:
            target = worker if case == "disabled" else boss
            if case == "issuer_untrusted":
                target.trust_level = "standard"
            else:
                target.enabled = False
            session.add(target)
        if case in {"role_removed", "issuer_role_removed"}:
            await session.exec(
                delete(McPrincipalRole).where(
                    McPrincipalRole.principal_id
                    == (worker.id if case == "role_removed" else boss.id)
                )
            )
        await session.commit()
        async with type(session)(session.bind, expire_on_commit=False) as fresh:
            with pytest.raises(service.WorkflowActorError) as exc:
                await service.authenticate_run_credential(token, fresh, now=when)
            assert str(exc.value) == code
            assert token not in str(exc.value)


@pytest.mark.parametrize("ttl", [0, 3601, True, 1.5, "900"])
def test_invalid_ttl_rejected(ttl):
    from types import SimpleNamespace

    with pytest.raises(ValidationError):
        request(SimpleNamespace(id=uuid4()), ttl_seconds=ttl)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "changes",
    [
        {"actor_class": "reviewer"},
        {"role_slug": "qa-reviewer"},
        {"worker_slug": "human"},
        {"allowed_record_types": frozenset({"human_approval"})},
    ],
)
async def test_invalid_grant_scope_rejected_before_insert(changes, monkeypatch):
    service = api()
    monkeypatch.setattr(settings, "auth_mode", AuthMode.CLERK)
    async with _in_memory_session() as session:
        _, worker = await seed(session)
        with pytest.raises(service.WorkflowActorError) as exc:
            await service.issue_run_credential(
                _auth(_user("user_boss")), request(worker, **changes), session, now=NOW
            )
        assert exc.value.code in {"invalid_grant", "principal_not_authorized"}
        assert not list((await session.exec(select(service.McWorkflowRunGrant))).all())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "clock", [NOW.replace(tzinfo=None), NOW.astimezone(timezone(timedelta(hours=1)))]
)
async def test_invalid_server_clock_rejected(clock, monkeypatch):
    service = api()
    monkeypatch.setattr(settings, "auth_mode", AuthMode.CLERK)
    async with _in_memory_session() as session:
        _, worker = await seed(session)
        with pytest.raises(service.WorkflowActorError) as exc:
            await service.issue_run_credential(
                _auth(_user("user_boss")), request(worker), session, now=clock
            )
        assert exc.value.code == "invalid_grant"


@pytest.mark.asyncio
async def test_rolled_back_issue_cannot_authenticate(monkeypatch):
    service = api()
    monkeypatch.setattr(settings, "auth_mode", AuthMode.CLERK)
    async with _in_memory_session() as session:
        _, worker = await seed(session)
        issued = await service.issue_run_credential(
            _auth(_user("user_boss")), request(worker), session, now=NOW
        )
        await session.rollback()
        with pytest.raises(service.WorkflowActorError) as exc:
            await service.authenticate_run_credential(issued.token, session, now=NOW)
        assert exc.value.code == "invalid_credential"


@pytest.mark.asyncio
async def test_snapshot_does_not_override_subsequent_revocation(monkeypatch):
    service = api()
    monkeypatch.setattr(settings, "auth_mode", AuthMode.CLERK)
    async with _in_memory_session() as session:
        _, worker = await seed(session)
        issued = await service.issue_run_credential(
            _auth(_user("user_boss")), request(worker), session, now=NOW
        )
        await session.commit()
        actor = await service.authenticate_run_credential(issued.token, session, now=NOW)
        await session.commit()
        async with type(session)(session.bind, expire_on_commit=False) as other:
            await service.revoke_run_credential(
                _auth(_user("user_boss")), issued.grant_id, other, now=NOW
            )
            await other.commit()
        assert actor.grant_id == issued.grant_id
        with pytest.raises(service.WorkflowActorError) as exc:
            await service.authenticate_run_credential(issued.token, session, now=NOW)
        assert exc.value.code == "credential_revoked"


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["issue", "revoke"])
async def test_shared_local_auth_cannot_issue_or_revoke(operation, monkeypatch):
    service = api()
    monkeypatch.setattr(settings, "auth_mode", AuthMode.CLERK)
    async with _in_memory_session() as session:
        _, worker = await seed(session)
        issued = await service.issue_run_credential(
            _auth(_user("user_boss")), request(worker), session, now=NOW
        )
        monkeypatch.setattr(settings, "auth_mode", AuthMode.LOCAL)
        with pytest.raises(service.WorkflowActorError) as exc:
            if operation == "issue":
                await service.issue_run_credential(
                    _auth(_user("user_boss")), request(worker), session, now=NOW
                )
            else:
                await service.revoke_run_credential(
                    _auth(_user("user_boss")), issued.grant_id, session, now=NOW
                )
        assert exc.value.code == "human_session_required"

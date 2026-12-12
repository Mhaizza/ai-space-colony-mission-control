"""Workflow Human requires verified Clerk identity and explicit registration."""

import importlib

import pytest
from sqlalchemy import update
from sqlmodel import select

from app.core.auth_mode import AuthMode
from app.core.config import settings
from app.models.mc_approval import McPrincipal, McPrincipalRole

from .test_principal_resolver import _auth, _in_memory_session, _user


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case,code",
    [
        ("valid", None),
        ("local", "human_session_required"),
        ("unregistered", "principal_not_registered"),
        ("disabled", "principal_disabled"),
        ("ai", "principal_not_authorized"),
        ("standard", "principal_not_authorized"),
        ("role", "principal_not_authorized"),
        ("local_subject", "human_session_required"),
    ],
)
async def test_workflow_human_gate(case, code, monkeypatch):
    api = importlib.import_module("app.mission.workflow_human_identity")
    monkeypatch.setattr(
        settings, "auth_mode", AuthMode.LOCAL if case == "local" else AuthMode.CLERK
    )
    subject = "local-auth-user" if case in {"local", "local_subject"} else "user_boss"
    async with _in_memory_session() as session:
        principal = McPrincipal(
            principal_type="ai" if case == "ai" else "human",
            display_name="Boss",
            trust_level="standard" if case == "standard" else "trusted",
            enabled=case != "disabled",
            external_provider="local" if case == "local" else "clerk",
            external_subject=subject,
        )
        if case != "unregistered":
            session.add(principal)
            await session.flush()
            if case != "role":
                session.add(McPrincipalRole(principal_id=principal.id, role_slug="human-owner"))
            await session.commit()
        before = list((await session.exec(select(McPrincipal))).all())
        if code:
            with pytest.raises(api.WorkflowActorError) as exc:
                await api.resolve_workflow_human(_auth(_user(subject)), session)
            assert exc.value.code == code
            assert str(exc.value) == code
        else:
            actor = await api.resolve_workflow_human(_auth(_user(subject)), session)
            assert actor.actor_id == principal.id
            assert actor.actor_class == "human"
            assert actor.run_id is None and actor.grant_id is None
            assert actor.auth_provider == "clerk"
        assert list((await session.exec(select(McPrincipal))).all()) == before


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change,code",
    [
        ({"enabled": False}, "principal_disabled"),
        ({"trust_level": "standard"}, "principal_not_authorized"),
        ({"principal_type": "ai"}, "principal_not_authorized"),
    ],
)
async def test_retained_human_instance_does_not_override_external_change(change, code, monkeypatch):
    api = importlib.import_module("app.mission.workflow_human_identity")
    monkeypatch.setattr(settings, "auth_mode", AuthMode.CLERK)
    async with _in_memory_session() as session:
        principal = McPrincipal(
            principal_type="human",
            display_name="Boss",
            trust_level="trusted",
            enabled=True,
            external_provider="clerk",
            external_subject="user_boss",
        )
        session.add(principal)
        await session.flush()
        session.add(McPrincipalRole(principal_id=principal.id, role_slug="human-owner"))
        await session.commit()
        await api.resolve_workflow_human(_auth(_user("user_boss")), session)
        await session.commit()
        async with type(session)(session.bind, expire_on_commit=False) as external:
            await external.exec(
                update(McPrincipal).where(McPrincipal.id == principal.id).values(**change)
            )
            await external.commit()
        with pytest.raises(api.WorkflowActorError) as exc:
            await api.resolve_workflow_human(_auth(_user("user_boss")), session)
        assert exc.value.code == code

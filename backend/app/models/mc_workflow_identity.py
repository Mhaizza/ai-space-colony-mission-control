"""Credential custody only; never the source of workflow task state."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, CheckConstraint, Column, DateTime, UniqueConstraint
from sqlmodel import Field

from app.models.base import QueryModel


class McWorkflowRunGrant(QueryModel, table=True):
    """Immutable issued scope plus a monotonic revocation marker."""

    __tablename__ = "mc_workflow_run_grant"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (
        UniqueConstraint("secret_digest", name="uq_mc_workflow_run_grant_digest"),
        CheckConstraint("repo_id > 0 AND card > 0", name="ck_mc_workflow_run_grant_scope"),
        CheckConstraint("expires_at > issued_at", name="ck_mc_workflow_run_grant_expiry"),
    )
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    principal_id: UUID = Field(foreign_key="mc_principal.id")
    issued_by_principal_id: UUID = Field(foreign_key="mc_principal.id")
    actor_class: str = Field(max_length=16)
    run_id: UUID
    mission_id: UUID
    repo_id: int
    card: int
    worker_slug: str = Field(max_length=64)
    role_slug: str = Field(max_length=64)
    allowed_record_types: list[str] = Field(sa_column=Column(JSON, nullable=False))
    secret_digest: str = Field(max_length=64, repr=False)
    issued_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    expires_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    revoked_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    revoked_by_principal_id: UUID | None = Field(default=None, foreign_key="mc_principal.id")

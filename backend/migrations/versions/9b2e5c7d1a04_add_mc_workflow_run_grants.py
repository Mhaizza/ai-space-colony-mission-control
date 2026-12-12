"""Add workflow run credentials only.

Revision ID: 9b2e5c7d1a04
Revises: 8a1f4d6e2c9b
"""

import sqlalchemy as sa
from alembic import op

revision = "9b2e5c7d1a04"
down_revision = "8a1f4d6e2c9b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mc_workflow_run_grant",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("principal_id", sa.Uuid(), sa.ForeignKey("mc_principal.id"), nullable=False),
        sa.Column(
            "issued_by_principal_id", sa.Uuid(), sa.ForeignKey("mc_principal.id"), nullable=False
        ),
        sa.Column("actor_class", sa.String(16), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("mission_id", sa.Uuid(), nullable=False),
        sa.Column("repo_id", sa.Integer(), nullable=False),
        sa.Column("card", sa.Integer(), nullable=False),
        sa.Column("worker_slug", sa.String(64), nullable=False),
        sa.Column("role_slug", sa.String(64), nullable=False),
        sa.Column("allowed_record_types", sa.JSON(), nullable=False),
        sa.Column("secret_digest", sa.String(64), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "revoked_by_principal_id", sa.Uuid(), sa.ForeignKey("mc_principal.id"), nullable=True
        ),
        sa.UniqueConstraint("secret_digest", name="uq_mc_workflow_run_grant_digest"),
        sa.CheckConstraint("repo_id > 0 AND card > 0", name="ck_mc_workflow_run_grant_scope"),
        sa.CheckConstraint("expires_at > issued_at", name="ck_mc_workflow_run_grant_expiry"),
    )


def downgrade() -> None:
    op.drop_table("mc_workflow_run_grant")

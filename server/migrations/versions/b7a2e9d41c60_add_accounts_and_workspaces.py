"""add accounts and workspaces, and scope models to a workspace

Replaces the free-text user_id on model and model_version: from here on a caller's identity
comes from their token, and what they own comes from the workspaces they belong to. The
workspace also sits directly on model_version because a version exists before it is linked to
a model, and every /model_versions/... route has to authorize against it.

Written for the empty database this project moved to, so the NOT NULL columns need no
backfill. A database that already holds models would have to assign them to a workspace first.

Supabase serves the public schema over its REST API, so this also switches row-level security
on, with no policies, for every table. The server's secret key bypasses RLS; the publishable
key must read nothing, because these tables hold password hashes.

Revision ID: b7a2e9d41c60
Revises: 4d3c31bd85bd
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7a2e9d41c60"
down_revision: Union[str, Sequence[str], None] = "4d3c31bd85bd"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _created_at():
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )


def _set_rls(enabled):
    bind = op.get_bind()
    verb = "ENABLE" if enabled else "DISABLE"
    for table in sa.inspect(bind).get_table_names(schema="public"):
        op.execute(f'ALTER TABLE public."{table}" {verb} ROW LEVEL SECURITY')


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "app_user",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("email", sa.Text(), nullable=False, unique=True),
        sa.Column("full_name", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sessions_revoked_at", sa.DateTime(timezone=True), nullable=True),
        _created_at(),
    )
    op.create_table(
        "workspace",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("slug", sa.Text(), nullable=False, unique=True),
        sa.Column("owner_id", sa.Text(), sa.ForeignKey("app_user.id"), nullable=False),
        sa.Column(
            "deploy_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        _created_at(),
    )
    op.create_table(
        "workspace_member",
        sa.Column(
            "workspace_id",
            sa.Text(),
            sa.ForeignKey("workspace.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            sa.Text(),
            sa.ForeignKey("app_user.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column(
            "joined_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("role IN ('owner', 'member')", name="ck_workspace_member_role"),
    )
    op.create_index("ix_workspace_member_user_id", "workspace_member", ["user_id"])
    op.create_table(
        "workspace_removal",
        sa.Column(
            "workspace_id",
            sa.Text(),
            sa.ForeignKey("workspace.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            sa.Text(),
            sa.ForeignKey("app_user.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "workspace_invite",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.Text(),
            sa.ForeignKey("workspace.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("token_hash", sa.Text(), nullable=False, unique=True),
        sa.Column("created_by", sa.Text(), sa.ForeignKey("app_user.id"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        _created_at(),
    )
    op.create_table(
        "refresh_token",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Text(),
            sa.ForeignKey("app_user.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("family_id", sa.Text(), nullable=False, index=True),
        sa.Column("token_hash", sa.Text(), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        _created_at(),
    )
    op.create_table(
        "email_token",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Text(),
            sa.ForeignKey("app_user.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("token_hash", sa.Text(), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pending_password_hash", sa.Text(), nullable=True),
        sa.Column("pending_full_name", sa.Text(), nullable=True),
        _created_at(),
        sa.CheckConstraint("purpose IN ('verify', 'reset')", name="ck_email_token_purpose"),
    )

    op.drop_constraint("uq_model_user_id_name", "model", type_="unique")
    op.drop_column("model", "user_id")
    op.add_column(
        "model", sa.Column("workspace_id", sa.Text(), sa.ForeignKey("workspace.id"), nullable=False)
    )
    op.add_column(
        "model", sa.Column("created_by", sa.Text(), sa.ForeignKey("app_user.id"), nullable=False)
    )
    op.create_unique_constraint("uq_model_workspace_id_name", "model", ["workspace_id", "name"])

    op.drop_column("model_version", "user_id")
    op.add_column(
        "model_version",
        sa.Column("workspace_id", sa.Text(), sa.ForeignKey("workspace.id"), nullable=False),
    )
    op.add_column(
        "model_version",
        sa.Column("uploaded_by", sa.Text(), sa.ForeignKey("app_user.id"), nullable=False),
    )
    op.create_index("ix_model_version_workspace_id", "model_version", ["workspace_id"])

    _set_rls(True)


def downgrade() -> None:
    """Downgrade schema."""
    _set_rls(False)

    op.drop_index("ix_model_version_workspace_id", table_name="model_version")
    op.drop_column("model_version", "uploaded_by")
    op.drop_column("model_version", "workspace_id")
    op.add_column("model_version", sa.Column("user_id", sa.Text(), nullable=False))

    op.drop_constraint("uq_model_workspace_id_name", "model", type_="unique")
    op.drop_column("model", "created_by")
    op.drop_column("model", "workspace_id")
    op.add_column("model", sa.Column("user_id", sa.Text(), nullable=False))
    op.create_unique_constraint("uq_model_user_id_name", "model", ["user_id", "name"])

    op.drop_table("email_token")
    op.drop_table("refresh_token")
    op.drop_table("workspace_invite")
    op.drop_table("workspace_removal")
    op.drop_table("workspace_member")
    op.drop_table("workspace")
    op.drop_table("app_user")

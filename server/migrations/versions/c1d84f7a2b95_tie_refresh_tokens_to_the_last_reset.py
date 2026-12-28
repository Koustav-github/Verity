"""tie refresh tokens to the password reset they were issued under

A reset changes app_user.sessions_revoked_at. A refresh token keeps the value it was issued
under, so any later reset ends it by no longer matching, with no clock times to compare.

Existing tokens get null, which matches everyone who has never reset their password. Anyone who
has will need to log in once more.

Revision ID: c1d84f7a2b95
Revises: b7a2e9d41c60
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c1d84f7a2b95"
down_revision: Union[str, Sequence[str], None] = "b7a2e9d41c60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "refresh_token",
        sa.Column("user_sessions_revoked_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("refresh_token", "user_sessions_revoked_at")

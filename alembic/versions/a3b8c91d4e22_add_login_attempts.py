"""add_login_attempts

Revision ID: a3b8c91d4e22
Revises: 9f4a2c8e1b10
Create Date: 2026-12-23 03:15:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a3b8c91d4e22"
down_revision: str | Sequence[str] | None = "9f4a2c8e1b10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create login_attempts table for durable multi-replica rate limiting."""
    op.create_table(
        "login_attempts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("client_ip", sa.String(length=64), nullable=False),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_login_attempts_client_ip"), "login_attempts", ["client_ip"], unique=False
    )
    op.create_index(
        op.f("ix_login_attempts_attempted_at"), "login_attempts", ["attempted_at"], unique=False
    )


def downgrade() -> None:
    """Drop login_attempts table."""
    op.drop_index(op.f("ix_login_attempts_attempted_at"), table_name="login_attempts")
    op.drop_index(op.f("ix_login_attempts_client_ip"), table_name="login_attempts")
    op.drop_table("login_attempts")

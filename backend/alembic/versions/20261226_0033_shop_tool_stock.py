"""Add shop_tool_stock (units of each tool a shop holds, to track remaining tool life).

New table only; nothing existing is changed.

Revision ID: 20261226_0033
Revises: 20261225_0032
Create Date: 2026-12-26
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261226_0033"
down_revision = "20261225_0032"
branch_labels = None
depends_on = None


def _uuid(bind):
    return postgresql.UUID(as_uuid=True) if bind.dialect.name == "postgresql" else sa.CHAR(32)


def upgrade() -> None:
    bind = op.get_bind()
    U = _uuid(bind)
    if "shop_tool_stock" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "shop_tool_stock",
        sa.Column("id", U, primary_key=True),
        sa.Column("user_id", U, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tool_id", sa.String(120), nullable=False),
        sa.Column("supplier", sa.String(80), nullable=False),
        sa.Column("units_on_hand", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("counted_from", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "tool_id", "supplier", name="uq_shop_tool_stock"),
    )
    op.create_index("ix_shop_tool_stock_user_id", "shop_tool_stock", ["user_id"])


def downgrade() -> None:
    bind = op.get_bind()
    if "shop_tool_stock" in sa.inspect(bind).get_table_names():
        op.drop_table("shop_tool_stock")

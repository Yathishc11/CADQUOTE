"""Add tool_usage (tool life each quote uses, for the tool-life ledger).

New table only; nothing existing is changed.

Revision ID: 20261225_0032
Revises: 20261224_0031
Create Date: 2026-12-25
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261225_0032"
down_revision = "20261224_0031"
branch_labels = None
depends_on = None


def _uuid(bind):
    return postgresql.UUID(as_uuid=True) if bind.dialect.name == "postgresql" else sa.CHAR(32)


def upgrade() -> None:
    bind = op.get_bind()
    U = _uuid(bind)
    if "tool_usage" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "tool_usage",
        sa.Column("id", U, primary_key=True),
        sa.Column("quote_id", U, sa.ForeignKey("quotes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("quote_root_id", U, nullable=False),
        sa.Column("user_id", U, nullable=False),
        sa.Column("cad_file_id", U, nullable=True),
        sa.Column("tool_id", sa.String(120), nullable=False),
        sa.Column("supplier", sa.String(80), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("minutes", sa.Float(), nullable=False),
        sa.Column("life_min", sa.Float(), nullable=False),
        sa.Column("price_per_life_inr", sa.Float(), nullable=False),
        sa.Column("regrinds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("price_each_inr", sa.Float(), nullable=False, server_default="0"),
        sa.Column("regrind_cost_inr", sa.Float(), nullable=False, server_default="0"),
        sa.Column("edges_per_insert", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    for col in ("quote_id", "quote_root_id", "user_id", "tool_id"):
        op.create_index(f"ix_tool_usage_{col}", "tool_usage", [col])


def downgrade() -> None:
    bind = op.get_bind()
    if "tool_usage" in sa.inspect(bind).get_table_names():
        op.drop_table("tool_usage")

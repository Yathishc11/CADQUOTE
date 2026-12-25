"""Add tool_catalog (the shared tool library, held in the database).

New table only; nothing existing is changed. Rows are loaded with
`python -m app.manage import-tools <file.csv>`.

Revision ID: 20261227_0034
Revises: 20261226_0033
Create Date: 2026-12-27
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261227_0034"
down_revision = "20261226_0033"
branch_labels = None
depends_on = None


def _uuid(bind):
    return postgresql.UUID(as_uuid=True) if bind.dialect.name == "postgresql" else sa.CHAR(32)


def upgrade() -> None:
    bind = op.get_bind()
    if "tool_catalog" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "tool_catalog",
        sa.Column("id", _uuid(bind), primary_key=True),
        sa.Column("tool_id", sa.String(120), nullable=False),
        sa.Column("supplier", sa.String(80), nullable=False),
        sa.Column("series", sa.String(160), nullable=False, server_default=""),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("diameter_mm", sa.Float(), nullable=False),
        sa.Column("thread", sa.String(20), nullable=False, server_default=""),
        sa.Column("flutes", sa.Integer(), nullable=True),
        sa.Column("coating", sa.String(60), nullable=False, server_default=""),
        sa.Column("iso_groups", sa.String(30), nullable=False),
        sa.Column("price_inr", sa.Float(), nullable=False),
        sa.Column("life_min", sa.Float(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="unverified"),
        sa.Column("pack_qty", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("edges_per_insert", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("regrinds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("regrind_cost_inr", sa.Float(), nullable=False, server_default="0"),
        sa.Column("dia_min_mm", sa.Float(), nullable=True),
        sa.Column("dia_max_mm", sa.Float(), nullable=True),
    )
    op.create_index("ix_tool_catalog_tool_id", "tool_catalog", ["tool_id"])


def downgrade() -> None:
    bind = op.get_bind()
    if "tool_catalog" in sa.inspect(bind).get_table_names():
        op.drop_table("tool_catalog")

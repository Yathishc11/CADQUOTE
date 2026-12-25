"""Add brep_pocket_data to geometry_analyses (closed pockets recognised in the B-rep).

Additive and nullable: existing rows keep NULL and are priced as before.

Revision ID: 20261224_0031
Revises: 20261224_0030
Create Date: 2026-12-24
"""
import sqlalchemy as sa
from alembic import op

revision = "20261224_0031"
down_revision = "20261224_0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {col["name"] for col in inspector.get_columns("geometry_analyses")}

    if "brep_pocket_data" not in columns:
        op.add_column("geometry_analyses", sa.Column("brep_pocket_data", sa.JSON(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {col["name"] for col in inspector.get_columns("geometry_analyses")}

    if "brep_pocket_data" in columns:
        op.drop_column("geometry_analyses", "brep_pocket_data")

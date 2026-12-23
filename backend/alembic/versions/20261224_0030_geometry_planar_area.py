"""Add planar_area_cm2 to geometry_analyses (flat vs curved finishing time).

Additive and nullable: existing rows keep NULL and are priced as before
(all surface treated as curved) until they are re-analysed.

Revision ID: 20261224_0030
Revises: 20261025_0029
Create Date: 2026-12-24
"""
import sqlalchemy as sa
from alembic import op

revision = "20261224_0030"
down_revision = "20261025_0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {col["name"] for col in inspector.get_columns("geometry_analyses")}

    if "planar_area_cm2" not in columns:
        op.add_column("geometry_analyses", sa.Column("planar_area_cm2", sa.Float(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {col["name"] for col in inspector.get_columns("geometry_analyses")}

    if "planar_area_cm2" in columns:
        op.drop_column("geometry_analyses", "planar_area_cm2")

"""Add forecast.area_ha: area sown in the latest published year.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("forecast", sa.Column("area_ha", sa.Float, nullable=True))


def downgrade() -> None:
    op.drop_column("forecast", "area_ha")

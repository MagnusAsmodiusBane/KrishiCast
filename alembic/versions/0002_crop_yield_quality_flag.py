"""Add crop_yield.quality_flag for yields kept but marked as doubtful.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-07
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("crop_yield", sa.Column("quality_flag", sa.String(20), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("crop_yield") as batch:
        batch.drop_column("quality_flag")

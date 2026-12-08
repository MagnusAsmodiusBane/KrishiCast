"""Initial data tables: districts, crosswalk, yields, weather, soil, climate indices.

Revision ID: 0001
Revises:
Create Date: 2026-12-06
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

JSONType = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "district",
        sa.Column("district_id", sa.String(120), primary_key=True),
        sa.Column("state", sa.String(80), nullable=False),
        sa.Column("district", sa.String(80), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("lat", sa.Float, nullable=False),
        sa.Column("lon", sa.Float, nullable=False),
        sa.Column("area_km2", sa.Float, nullable=False),
        sa.Column("geometry", JSONType, nullable=True),
    )
    op.create_index("ix_district_state", "district", ["state"])

    op.create_table(
        "district_alias",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("source_state", sa.String(80), nullable=False),
        sa.Column("source_district", sa.String(80), nullable=False),
        sa.Column(
            "district_id", sa.String(120), sa.ForeignKey("district.district_id"), nullable=True
        ),
        sa.Column("method", sa.String(20), nullable=False),
        sa.Column("score", sa.Float, nullable=False),
        sa.UniqueConstraint("source_state", "source_district"),
    )
    op.create_index("ix_district_alias_district_id", "district_alias", ["district_id"])

    op.create_table(
        "crop_yield",
        sa.Column(
            "district_id", sa.String(120), sa.ForeignKey("district.district_id"), primary_key=True
        ),
        sa.Column("crop", sa.String(20), primary_key=True),
        sa.Column("year", sa.Integer, primary_key=True),
        sa.Column("area_ha", sa.Float, nullable=False),
        sa.Column("production_t", sa.Float, nullable=False),
        sa.Column("yield_t_ha", sa.Float, nullable=False),
    )

    op.create_table(
        "weather_daily",
        sa.Column(
            "district_id", sa.String(120), sa.ForeignKey("district.district_id"), primary_key=True
        ),
        sa.Column("date", sa.Date, primary_key=True),
        sa.Column("tmax", sa.REAL, nullable=True),
        sa.Column("tmin", sa.REAL, nullable=True),
        sa.Column("precip", sa.REAL, nullable=True),
        sa.Column("radiation", sa.REAL, nullable=True),
        sa.Column("rh", sa.REAL, nullable=True),
        sa.Column("soil_wetness", sa.REAL, nullable=True),
        sa.Column("source", sa.String(30), nullable=False),
    )

    op.create_table(
        "weather_forecast",
        sa.Column(
            "district_id", sa.String(120), sa.ForeignKey("district.district_id"), primary_key=True
        ),
        sa.Column("issued_on", sa.Date, primary_key=True),
        sa.Column("date", sa.Date, primary_key=True),
        sa.Column("tmax", sa.REAL, nullable=True),
        sa.Column("tmin", sa.REAL, nullable=True),
        sa.Column("precip", sa.REAL, nullable=True),
        sa.Column("radiation", sa.REAL, nullable=True),
        sa.Column("rh", sa.REAL, nullable=True),
        sa.Column("source", sa.String(30), nullable=False),
    )

    op.create_table(
        "soil",
        sa.Column(
            "district_id", sa.String(120), sa.ForeignKey("district.district_id"), primary_key=True
        ),
        sa.Column("clay_pct", sa.Float, nullable=True),
        sa.Column("sand_pct", sa.Float, nullable=True),
        sa.Column("silt_pct", sa.Float, nullable=True),
        sa.Column("soc_g_kg", sa.Float, nullable=True),
        sa.Column("ph", sa.Float, nullable=True),
        sa.Column("cec_cmol_kg", sa.Float, nullable=True),
        sa.Column("nitrogen_g_kg", sa.Float, nullable=True),
    )

    op.create_table(
        "climate_index",
        sa.Column("index_name", sa.String(20), primary_key=True),
        sa.Column("year", sa.Integer, primary_key=True),
        sa.Column("month", sa.Integer, primary_key=True),
        sa.Column("value", sa.Float, nullable=False),
    )


def downgrade() -> None:
    for table in (
        "climate_index",
        "soil",
        "weather_forecast",
        "weather_daily",
        "crop_yield",
        "district_alias",
        "district",
    ):
        op.drop_table(table)

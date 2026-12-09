"""Serving tables: published forecast runs, per-district forecasts, drivers, reports.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

JSONType = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "forecast_run",
        sa.Column("run_id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("crop", sa.String(20), nullable=False),
        sa.Column("season_year", sa.Integer, nullable=False),
        sa.Column("as_of", sa.Date, nullable=False),
        sa.Column("season_observed", sa.Float, nullable=False),
        sa.Column("method", sa.String(10), nullable=False),
        sa.Column("analog_years", JSONType, nullable=False),
        sa.Column("nino_state", sa.Float, nullable=True),
        sa.Column("history_lag", sa.Integer, nullable=False),
        sa.Column("latest_yield_year", sa.Integer, nullable=False),
        sa.Column("coverage", sa.Float, nullable=False),
        sa.Column("model_version", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_latest", sa.Boolean, nullable=False),
    )
    op.create_index("ix_forecast_run_crop_latest", "forecast_run", ["crop", "is_latest"])
    op.create_table(
        "forecast",
        sa.Column(
            "run_id",
            sa.Integer,
            sa.ForeignKey("forecast_run.run_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "district_id", sa.String(120), sa.ForeignKey("district.district_id"), primary_key=True
        ),
        sa.Column("trend_t_ha", sa.Float, nullable=False),
        sa.Column("nowcast_t_ha", sa.Float, nullable=False),
        sa.Column("lower_t_ha", sa.Float, nullable=True),
        sa.Column("upper_t_ha", sa.Float, nullable=True),
        sa.Column("scenario_p10_t_ha", sa.Float, nullable=False),
        sa.Column("scenario_p90_t_ha", sa.Float, nullable=False),
        sa.Column("change_vs_trend_pct", sa.Float, nullable=False),
        sa.Column("latest_yield_t_ha", sa.Float, nullable=True),
    )
    op.create_table(
        "forecast_driver",
        sa.Column(
            "run_id",
            sa.Integer,
            sa.ForeignKey("forecast_run.run_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "district_id", sa.String(120), sa.ForeignKey("district.district_id"), primary_key=True
        ),
        sa.Column("rank", sa.Integer, primary_key=True),
        sa.Column("driver", sa.String(80), nullable=False),
        sa.Column("detail", sa.String(160), nullable=False),
        sa.Column("impact_t_ha", sa.Float, nullable=False),
    )
    op.create_table(
        "report",
        sa.Column("name", sa.String(60), primary_key=True),
        sa.Column("payload", JSONType, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("report")
    op.drop_table("forecast_driver")
    op.drop_table("forecast")
    op.drop_index("ix_forecast_run_crop_latest", table_name="forecast_run")
    op.drop_table("forecast_run")

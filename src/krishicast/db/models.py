"""SQLAlchemy models for the phase-1 tables.

Forecast and model-run tables arrive in later migrations, together with the code
that writes them.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import JSON, REAL, Date, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

JSONType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


class District(Base):
    __tablename__ = "district"

    district_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    state: Mapped[str] = mapped_column(String(80), index=True)
    district: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(80))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    area_km2: Mapped[float] = mapped_column(Float)
    geometry: Mapped[dict | None] = mapped_column(JSONType, nullable=True)


class DistrictAlias(Base):
    """How each district spelling in the crop files was matched (the crosswalk)."""

    __tablename__ = "district_alias"
    __table_args__ = (UniqueConstraint("source_state", "source_district"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_state: Mapped[str] = mapped_column(String(80))
    source_district: Mapped[str] = mapped_column(String(80))
    district_id: Mapped[str | None] = mapped_column(
        ForeignKey("district.district_id"), nullable=True, index=True
    )
    method: Mapped[str] = mapped_column(String(20))
    score: Mapped[float] = mapped_column(Float)


class CropYield(Base):
    __tablename__ = "crop_yield"

    district_id: Mapped[str] = mapped_column(ForeignKey("district.district_id"), primary_key=True)
    crop: Mapped[str] = mapped_column(String(20), primary_key=True)
    year: Mapped[int] = mapped_column(Integer, primary_key=True)
    area_ha: Mapped[float] = mapped_column(Float)
    production_t: Mapped[float] = mapped_column(Float)
    yield_t_ha: Mapped[float] = mapped_column(Float)
    # None, or "suspect_low": kept, but far below the district's usual yield.
    quality_flag: Mapped[str | None] = mapped_column(String(20), nullable=True)


class WeatherDaily(Base):
    """Observed daily weather (NASA POWER). REAL keeps the ~8M-row table compact."""

    __tablename__ = "weather_daily"

    district_id: Mapped[str] = mapped_column(ForeignKey("district.district_id"), primary_key=True)
    date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    tmax: Mapped[float | None] = mapped_column(REAL)
    tmin: Mapped[float | None] = mapped_column(REAL)
    precip: Mapped[float | None] = mapped_column(REAL)
    radiation: Mapped[float | None] = mapped_column(REAL)
    rh: Mapped[float | None] = mapped_column(REAL)
    soil_wetness: Mapped[float | None] = mapped_column(REAL)
    source: Mapped[str] = mapped_column(String(30))


class WeatherForecast(Base):
    """Daily forecasts, kept per issue date so past forecasts can be audited."""

    __tablename__ = "weather_forecast"

    district_id: Mapped[str] = mapped_column(ForeignKey("district.district_id"), primary_key=True)
    issued_on: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    tmax: Mapped[float | None] = mapped_column(REAL)
    tmin: Mapped[float | None] = mapped_column(REAL)
    precip: Mapped[float | None] = mapped_column(REAL)
    radiation: Mapped[float | None] = mapped_column(REAL)
    rh: Mapped[float | None] = mapped_column(REAL)
    source: Mapped[str] = mapped_column(String(30))


class Soil(Base):
    __tablename__ = "soil"

    district_id: Mapped[str] = mapped_column(ForeignKey("district.district_id"), primary_key=True)
    clay_pct: Mapped[float | None] = mapped_column(Float)
    sand_pct: Mapped[float | None] = mapped_column(Float)
    silt_pct: Mapped[float | None] = mapped_column(Float)
    soc_g_kg: Mapped[float | None] = mapped_column(Float)
    ph: Mapped[float | None] = mapped_column(Float)
    cec_cmol_kg: Mapped[float | None] = mapped_column(Float)
    nitrogen_g_kg: Mapped[float | None] = mapped_column(Float)


class ClimateIndex(Base):
    """Monthly climate drivers: nino34 (El Nino) and dmi (Indian Ocean Dipole)."""

    __tablename__ = "climate_index"

    index_name: Mapped[str] = mapped_column(String(20), primary_key=True)
    year: Mapped[int] = mapped_column(Integer, primary_key=True)
    month: Mapped[int] = mapped_column(Integer, primary_key=True)
    value: Mapped[float] = mapped_column(Float)

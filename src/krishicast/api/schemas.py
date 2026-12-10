"""Response models: these define the JSON the frontend receives (and the OpenAPI docs)."""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel, ConfigDict, Field


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Health(Out):
    status: str
    database: bool


class DistrictOut(Out):
    district_id: str = Field(examples=["maharashtra--pune"])
    name: str
    state: str
    lat: float
    lon: float


class CropHistory(Out):
    crop: str
    first_year: int
    last_year: int
    n_years: int


class DistrictDetail(DistrictOut):
    area_km2: float
    crops: list[CropHistory]


class YieldPoint(Out):
    year: int
    yield_t_ha: float
    area_ha: float
    production_t: float
    quality_flag: str | None = None


class RunOut(Out):
    run_id: int
    crop: str
    season_year: int
    as_of: dt.date
    season_observed: float = Field(description="Share of the season with observed weather, 0-1")
    method: str = Field(description="Where the rest of the season's weather comes from")
    analog_years: list[int]
    nino_state: float | None = Field(description="Niño 3.4 anomaly, last 3 published months")
    history_lag: int = Field(description="Official yields trail the season by this many years")
    latest_yield_year: int
    coverage: float = Field(description="Target coverage of the ranges (0.8 = 80%)")
    model_version: str
    created_at: dt.datetime


class CropOut(Out):
    crop: str
    season_months: list[int]
    latest_run: RunOut | None


class ForecastRow(Out):
    district_id: str
    name: str
    state: str
    trend_t_ha: float
    nowcast_t_ha: float
    lower_t_ha: float | None
    upper_t_ha: float | None
    change_vs_trend_pct: float
    area_ha: float | None = Field(description="Area sown in the latest published year")


class ForecastMap(Out):
    run: RunOut
    forecasts: list[ForecastRow]


class Driver(Out):
    driver: str
    detail: str
    impact_t_ha: float


class RunPoint(Out):
    """One published forecast of the same season: how the forecast moved."""

    run_id: int
    as_of: dt.date
    season_observed: float
    nowcast_t_ha: float
    lower_t_ha: float | None
    upper_t_ha: float | None


class ForecastDetail(Out):
    run: RunOut
    district: DistrictOut
    trend_t_ha: float
    nowcast_t_ha: float
    lower_t_ha: float | None
    upper_t_ha: float | None
    scenario_p10_t_ha: float
    scenario_p90_t_ha: float
    change_vs_trend_pct: float
    latest_yield_t_ha: float | None
    area_ha: float | None = Field(description="Area sown in the latest published year")
    drivers: list[Driver] = Field(description="Add up to nowcast - trend")
    season_runs: list[RunPoint]
    recent_yields: list[YieldPoint]


class Accuracy(Out):
    model_info: dict | None = None
    model_metrics: list[dict] | None = None
    nowcast_skill: list[dict] | None = None
    interval_coverage: list[dict] | None = None
    updated_at: dt.datetime | None = None


class Meta(Out):
    api_version: str
    crops_published: list[str]
    latest_as_of: dt.date | None
    nino_state: float | None
    model_version: str | None

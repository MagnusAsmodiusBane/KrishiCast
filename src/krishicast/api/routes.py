"""API endpoints, all under ``/api/v1`` and all read-only."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from krishicast import __version__
from krishicast.api import schemas as s
from krishicast.api.app import SessionDep
from krishicast.config import load_crop_config
from krishicast.db.models import CropYield, District, Forecast, ForecastDriver, ForecastRun, Report

router = APIRouter(prefix="/api/v1")

# Forecasts change when `publish` runs (weekly); district shapes almost never.
SHORT_CACHE = "public, max-age=300"
LONG_CACHE = "public, max-age=86400"


def _latest_run(session: Session, crop: str) -> ForecastRun | None:
    return session.scalars(
        select(ForecastRun)
        .where(ForecastRun.crop == crop, ForecastRun.is_latest)
        .order_by(ForecastRun.run_id.desc())
        .limit(1)
    ).first()


def _run_or_404(session: Session, crop: str, run_id: int | None) -> ForecastRun:
    if run_id is not None:
        run = session.get(ForecastRun, run_id)
        if run is None or run.crop != crop:
            raise HTTPException(404, f"No run {run_id} for {crop}")
        return run
    run = _latest_run(session, crop)
    if run is None:
        raise HTTPException(404, f"No published forecast for {crop!r}")
    return run


def _district_or_404(session: Session, district_id: str) -> District:
    d = session.get(District, district_id)
    if d is None:
        raise HTTPException(404, f"Unknown district {district_id!r}")
    return d


# ---------------------------------------------------------------- meta


@router.get("/meta", response_model=s.Meta, tags=["meta"])
def meta(response: Response, session: Session = SessionDep):
    runs = session.scalars(select(ForecastRun).where(ForecastRun.is_latest)).all()
    newest = max(runs, key=lambda r: r.as_of, default=None)
    response.headers["Cache-Control"] = SHORT_CACHE
    return s.Meta(
        api_version=__version__,
        crops_published=sorted({r.crop for r in runs}),
        latest_as_of=newest.as_of if newest else None,
        nino_state=newest.nino_state if newest else None,
        model_version=newest.model_version if newest else None,
    )


@router.get("/crops", response_model=list[s.CropOut], tags=["meta"])
def crops(response: Response, session: Session = SessionDep):
    response.headers["Cache-Control"] = SHORT_CACHE
    return [
        s.CropOut(crop=key, season_months=spec.season_months, latest_run=_latest_run(session, key))
        for key, spec in load_crop_config().crops.items()
    ]


@router.get("/accuracy", response_model=s.Accuracy, tags=["meta"])
def accuracy(response: Response, session: Session = SessionDep):
    """How good the forecasts are: backtest scores, range coverage, model facts."""
    reports = {r.name: r for r in session.scalars(select(Report)).all()}
    response.headers["Cache-Control"] = SHORT_CACHE
    names = ("model_info", "model_metrics", "nowcast_skill", "interval_coverage")
    return s.Accuracy(
        **{n: reports[n].payload for n in names if n in reports},
        updated_at=max((r.updated_at for r in reports.values()), default=None),
    )


# ---------------------------------------------------------------- districts


@router.get("/districts", response_model=list[s.DistrictOut], tags=["districts"])
def districts(
    response: Response,
    state: str | None = Query(None, description="Filter by state name (case-insensitive)"),
    q: str | None = Query(None, min_length=2, description="Search district names"),
    crop: str | None = Query(None, description="Only districts with yields of this crop"),
    session: Session = SessionDep,
):
    stmt = select(District).order_by(District.state, District.name)
    if state:
        stmt = stmt.where(func.lower(District.state) == state.lower())
    if q:
        stmt = stmt.where(func.lower(District.name).contains(q.lower()))
    if crop:
        grown = select(CropYield.district_id).where(CropYield.crop == crop).distinct()
        stmt = stmt.where(District.district_id.in_(grown))
    response.headers["Cache-Control"] = LONG_CACHE
    return session.scalars(stmt).all()


@router.get("/districts/geojson", tags=["districts"])
def districts_geojson(response: Response, session: Session = SessionDep) -> dict:
    """District boundaries (simplified) as GeoJSON, for the map. Join forecasts by id."""
    rows = session.execute(
        select(District.district_id, District.name, District.state, District.geometry)
    ).all()
    response.headers["Cache-Control"] = LONG_CACHE
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": did,
                "properties": {"district_id": did, "name": name, "state": state},
                "geometry": geom,
            }
            for did, name, state, geom in rows
            if geom
        ],
    }


@router.get("/districts/{district_id}", response_model=s.DistrictDetail, tags=["districts"])
def district(district_id: str, session: Session = SessionDep):
    d = _district_or_404(session, district_id)
    crops = session.execute(
        select(
            CropYield.crop,
            func.min(CropYield.year),
            func.max(CropYield.year),
            func.count(),
        )
        .where(CropYield.district_id == district_id)
        .group_by(CropYield.crop)
        .order_by(CropYield.crop)
    ).all()
    return s.DistrictDetail(
        **s.DistrictOut.model_validate(d).model_dump(),
        area_km2=d.area_km2,
        crops=[s.CropHistory(crop=c, first_year=a, last_year=b, n_years=n) for c, a, b, n in crops],
    )


@router.get(
    "/districts/{district_id}/yields", response_model=list[s.YieldPoint], tags=["districts"]
)
def district_yields(
    district_id: str, crop: str = Query(..., examples=["wheat"]), session: Session = SessionDep
):
    """Official yield history (DES), oldest first."""
    _district_or_404(session, district_id)
    return session.scalars(
        select(CropYield)
        .where(CropYield.district_id == district_id, CropYield.crop == crop)
        .order_by(CropYield.year)
    ).all()


# ---------------------------------------------------------------- forecasts


@router.get("/forecasts/{crop}", response_model=s.ForecastMap, tags=["forecasts"])
def forecasts(
    crop: str,
    response: Response,
    run_id: int | None = Query(None, description="A specific run (default: latest)"),
    session: Session = SessionDep,
):
    """Every district's forecast for a crop: the data behind the map and the table."""
    run = _run_or_404(session, crop, run_id)
    rows = session.execute(
        select(Forecast, District.name, District.state)
        .join(District, District.district_id == Forecast.district_id)
        .where(Forecast.run_id == run.run_id)
        .order_by(Forecast.change_vs_trend_pct)
    ).all()
    response.headers["Cache-Control"] = SHORT_CACHE
    return s.ForecastMap(
        run=run,
        forecasts=[
            s.ForecastRow(
                district_id=f.district_id,
                name=name,
                state=state,
                trend_t_ha=f.trend_t_ha,
                nowcast_t_ha=f.nowcast_t_ha,
                lower_t_ha=f.lower_t_ha,
                upper_t_ha=f.upper_t_ha,
                change_vs_trend_pct=f.change_vs_trend_pct,
                area_ha=f.area_ha,
            )
            for f, name, state in rows
        ],
    )


@router.get("/forecasts/{crop}/{district_id}", response_model=s.ForecastDetail, tags=["forecasts"])
def forecast_detail(
    crop: str,
    district_id: str,
    response: Response,
    run_id: int | None = Query(None, description="A specific run (default: latest)"),
    session: Session = SessionDep,
):
    """One district's forecast with its range, reasons, and how it moved this season."""
    run = _run_or_404(session, crop, run_id)
    d = _district_or_404(session, district_id)
    f = session.get(Forecast, (run.run_id, district_id))
    if f is None:
        raise HTTPException(404, f"No {crop} forecast for {district_id} in run {run.run_id}")
    drivers = session.scalars(
        select(ForecastDriver)
        .where(ForecastDriver.run_id == run.run_id, ForecastDriver.district_id == district_id)
        .order_by(ForecastDriver.rank)
    ).all()
    season_runs = session.execute(
        select(ForecastRun, Forecast)
        .join(Forecast, Forecast.run_id == ForecastRun.run_id)
        .where(
            ForecastRun.crop == crop,
            ForecastRun.season_year == run.season_year,
            Forecast.district_id == district_id,
        )
        .order_by(ForecastRun.as_of, ForecastRun.run_id)
    ).all()
    recent = session.scalars(
        select(CropYield)
        .where(CropYield.district_id == district_id, CropYield.crop == crop)
        .order_by(CropYield.year.desc())
        .limit(10)
    ).all()
    response.headers["Cache-Control"] = SHORT_CACHE
    return s.ForecastDetail(
        run=run,
        district=d,
        trend_t_ha=f.trend_t_ha,
        nowcast_t_ha=f.nowcast_t_ha,
        lower_t_ha=f.lower_t_ha,
        upper_t_ha=f.upper_t_ha,
        scenario_p10_t_ha=f.scenario_p10_t_ha,
        scenario_p90_t_ha=f.scenario_p90_t_ha,
        change_vs_trend_pct=f.change_vs_trend_pct,
        latest_yield_t_ha=f.latest_yield_t_ha,
        area_ha=f.area_ha,
        drivers=drivers,
        season_runs=[
            s.RunPoint(
                run_id=r.run_id,
                as_of=r.as_of,
                season_observed=r.season_observed,
                nowcast_t_ha=fc.nowcast_t_ha,
                lower_t_ha=fc.lower_t_ha,
                upper_t_ha=fc.upper_t_ha,
            )
            for r, fc in season_runs
        ],
        recent_yields=list(reversed(recent)),
    )

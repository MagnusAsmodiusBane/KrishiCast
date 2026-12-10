"""Publish forecasts to the database for the API: ``krishicast publish``.

For each crop: run the live nowcast for every district, explain it (grouped
TreeSHAP drivers, averaged over the weather scenarios) and write one
``forecast_run`` with its ``forecast`` and ``forecast_driver`` rows. Earlier runs
of the same crop stay (the website shows how a forecast moved during the season)
but lose their drivers to keep the database small; a run with the same weather
date as an earlier one replaces it. Accuracy tables from
``reports/`` and the model's metadata are stored as ``report`` documents.

The API only ever reads these tables, so it never loads the model or the weather.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
from pathlib import Path

import pandas as pd
from sqlalchemy import delete, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from krishicast.db.models import District, Forecast, ForecastDriver, ForecastRun, Report
from krishicast.ml.explain import grouped_drivers
from krishicast.ml.nowcast import DEFAULT_METHOD, LiveContext, live_nowcast

log = logging.getLogger(__name__)

TOP_DRIVERS = 6
SCENARIO_LINE = "Spread of weather scenarios"
COVERAGE = 0.80


def _f(v) -> float | None:
    """float or None (NaN/inf are not valid JSON or SQL values here)."""
    if v is None:
        return None
    v = float(v)
    return None if math.isnan(v) or math.isinf(v) else v


def explain_districts(ctx: LiveContext, res: pd.DataFrame, rows: pd.DataFrame) -> dict:
    """district_id -> drivers table that adds up to (nowcast - trend).

    Contributions are averaged over the weather scenarios, which explains the
    *average* scenario; the nowcast is the *median*, so the small difference gets
    its own line instead of being hidden."""
    contrib = ctx.model.contributions(rows)
    contrib["district_id"] = rows["district_id"].to_numpy()
    mean_contrib = contrib.groupby("district_id").mean()
    numeric = rows.select_dtypes("number").assign(district_id=rows["district_id"].to_numpy())
    mean_rows = numeric.groupby("district_id").mean()
    out = {}
    for r in res.itertuples():
        c = mean_contrib.loc[r.district_id]
        values = mean_rows.loc[r.district_id].copy()
        values["year"] = r.year
        table = grouped_drivers(c, values, top=TOP_DRIVERS)
        gap = (r.nowcast - r.trend_pred) - table["impact_t_ha"].sum()
        if abs(gap) >= 0.005:
            line = {
                "driver": SCENARIO_LINE,
                "detail": f"forecast is the middle of {int(r.n_scenarios)} possible seasons",
                "impact_t_ha": gap,
            }
            table = pd.concat([table, pd.DataFrame([line])], ignore_index=True)
        out[r.district_id] = table
    return out


def write_run(session: Session, res: pd.DataFrame, drivers: dict, model_meta: dict) -> int:
    known = set(session.scalars(select(District.district_id)))
    res = res[res["district_id"].isin(known)]
    if res.empty:
        raise ValueError("None of the forecast districts are in the database; run load-db first.")
    r0 = res.iloc[0]
    crop = str(r0["crop"])
    as_of = pd.Timestamp(r0["as_of"]).date()
    # Publishing again with the same weather date replaces that run (no duplicate
    # points in the season chart when the job re-runs before new weather arrives).
    same = select(ForecastRun.run_id).where(
        ForecastRun.crop == crop,
        ForecastRun.season_year == int(r0["year"]),
        ForecastRun.as_of == as_of,
    )
    same_ids = list(session.scalars(same))
    if same_ids:
        session.execute(delete(ForecastDriver).where(ForecastDriver.run_id.in_(same_ids)))
        session.execute(delete(Forecast).where(Forecast.run_id.in_(same_ids)))
        session.execute(delete(ForecastRun).where(ForecastRun.run_id.in_(same_ids)))
    session.execute(update(ForecastRun).where(ForecastRun.crop == crop).values(is_latest=False))
    old = select(ForecastRun.run_id).where(ForecastRun.crop == crop)
    session.execute(delete(ForecastDriver).where(ForecastDriver.run_id.in_(old)))
    run = ForecastRun(
        crop=crop,
        season_year=int(r0["year"]),
        as_of=as_of,
        season_observed=float(r0["season_observed"]),
        method=str(r0["method"]),
        analog_years=[int(a) for a in str(r0["analogs"]).split(",") if a],
        nino_state=_f(r0["nino_state"]),
        history_lag=int(r0["history_lag"]),
        latest_yield_year=int(r0["latest_yield_year"]),
        coverage=COVERAGE,
        model_version=f"{model_meta.get('version', '?')} {model_meta.get('trained_at', '')}"[:40],
        created_at=dt.datetime.now(dt.UTC),
        is_latest=True,
    )
    session.add(run)
    session.flush()
    session.add_all(
        Forecast(
            run_id=run.run_id,
            district_id=r.district_id,
            trend_t_ha=float(r.trend_pred),
            nowcast_t_ha=float(r.nowcast),
            lower_t_ha=_f(getattr(r, "lower", None)),
            upper_t_ha=_f(getattr(r, "upper", None)),
            scenario_p10_t_ha=float(r.scenario_p10),
            scenario_p90_t_ha=float(r.scenario_p90),
            change_vs_trend_pct=float(r.change_vs_trend_pct),
            latest_yield_t_ha=_f(r.yield_lag1),
            area_ha=_f(math.expm1(r.area_lag1_log)) if _f(r.area_lag1_log) is not None else None,
        )
        for r in res.itertuples()
    )
    session.add_all(
        ForecastDriver(
            run_id=run.run_id,
            district_id=did,
            rank=i,
            driver=str(d.driver)[:80],
            detail=str(d.detail)[:160],
            impact_t_ha=float(d.impact_t_ha),
        )
        for did, table in drivers.items()
        if did in known
        for i, d in enumerate(table.itertuples())
    )
    return run.run_id


def _records(df: pd.DataFrame) -> list[dict]:
    return [
        {k: (_f(v) if isinstance(v, int | float) else v) for k, v in r.items()}
        for r in df.to_dict("records")
    ]


def collect_reports(models_dir: Path, reports_dir: Path) -> dict[str, object]:
    """Accuracy tables and model facts for the website's "how good is it" page."""
    from krishicast.ml.intervals import coverage_table

    out: dict[str, object] = {}
    if (reports_dir / "metrics.csv").exists():
        out["model_metrics"] = _records(pd.read_csv(reports_dir / "metrics.csv"))
    if (reports_dir / "nowcast_skill.csv").exists():
        out["nowcast_skill"] = _records(pd.read_csv(reports_dir / "nowcast_skill.csv"))
    ranges = reports_dir / "predictions_with_ranges.parquet"
    if ranges.exists():
        summary, _ = coverage_table(pd.read_parquet(ranges))
        out["interval_coverage"] = _records(summary.reset_index())
    meta_path = models_dir / "lightgbm.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text())
        keys = (
            "version",
            "trained_at",
            "rain_source",
            "history_lag",
            "training_years",
            "training_rows",
            "target",
            "evaluation",
            "area_weighted",
        )
        out["model_info"] = {k: meta[k] for k in keys if k in meta}
    return out


def write_reports(session: Session, reports: dict[str, object]) -> None:
    now = dt.datetime.now(dt.UTC)
    for name, payload in reports.items():
        session.merge(Report(name=name, payload=payload, updated_at=now))


class DatabaseUnavailableError(RuntimeError):
    pass


def check_database(engine: Engine) -> None:
    """Connect once and check the serving tables exist, with a plain-words error."""
    from sqlalchemy import inspect
    from sqlalchemy.exc import OperationalError

    where = engine.url.render_as_string(hide_password=True)
    try:
        with engine.connect() as conn:
            tables = set(inspect(conn).get_table_names())
    except OperationalError as exc:
        raise DatabaseUnavailableError(
            f"Can't reach the database at {where}. Is PostgreSQL running? "
            "(pg_ctl -D ..\\pgdata status)"
        ) from exc
    missing = {"district", "forecast_run", "forecast", "forecast_driver", "report"} - tables
    if missing:
        raise DatabaseUnavailableError(
            f"The database at {where} is missing tables {sorted(missing)}: "
            "run `alembic upgrade head` (and `krishicast load-db` for districts)."
        )


def run(
    crops: list[str] | None = None,
    as_of: str | None = None,
    method: str = DEFAULT_METHOD,
    engine: Engine | None = None,
    models_dir: Path | None = None,
    reports_dir: Path | None = None,
) -> pd.DataFrame:
    from krishicast.db.session import make_engine
    from krishicast.ml.train import REPORTS_DIR

    engine = engine or make_engine()
    check_database(engine)  # fail in seconds, not after minutes of forecasting
    reports_dir = reports_dir or REPORTS_DIR
    ctx = LiveContext.load(models_dir)
    crops = crops or sorted(set(ctx.table["crop"]) & set(ctx.crops.crops))
    done = []
    for crop in crops:
        try:
            res, rows = live_nowcast(ctx, crop, as_of=as_of, method=method)
            drivers = explain_districts(ctx, res, rows)
            with Session(engine) as session, session.begin():
                run_id = write_run(session, res, drivers, ctx.model.meta)
        except ValueError as exc:  # one crop failing (e.g. missing weather) skips that crop
            log.error("Skipped %s: %s", crop, exc)
            done.append({"crop": crop, "run_id": None, "districts": 0, "note": str(exc)[:80]})
            continue
        r0 = res.iloc[0]
        log.info("Published %s %s: %d districts (run %d)", crop, r0["year"], len(res), run_id)
        done.append(
            {
                "crop": crop,
                "season": int(r0["year"]),
                "as_of": str(r0["as_of"]),
                "observed": float(r0["season_observed"]),
                "run_id": run_id,
                "districts": len(res),
                "note": "",
            }
        )
    with Session(engine) as session, session.begin():
        write_reports(session, collect_reports(ctx.models_dir, reports_dir))
    return pd.DataFrame(done)

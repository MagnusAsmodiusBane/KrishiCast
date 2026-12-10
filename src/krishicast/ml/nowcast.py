"""In-season nowcast: update a crop's forecast as the season's weather comes in.

Before sowing, nothing about this season's weather is known; by harvest, all of
it is. In between, the season is completed with *scenarios*:

1. Weather observed so far this season (NASA POWER, with IMD rainfall when the
   model was trained on it).
2. Then, for live forecasts, the next 16 days of the Open-Meteo forecast.
3. Then the rest of the season copied from past years ("analog years"): every
   earlier year by default, or (``method="enso"``) the 8 years whose El Niño state
   at the same time of year was closest to this year's. In the 2015-2022 backtest
   El Niño matching did not beat using all years, so it is an option, not the default.

Each completed season is run through the trained model; the nowcast is the
median over the scenarios. :func:`backtest` replays 2009-2022 at 0 %, 25 %, 50 %,
75 % and 100 % of each crop's season, with models trained only on earlier years
and analog years only from before the target year, to show how accuracy improves
as the season unfolds and whether El Niño matching beats using all past years.
Ranges are calibrated separately for each stage of the season (wide at sowing,
narrow at harvest) with the same conformal method as ``intervals``.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from krishicast.config import CropConfig, CropSpec
from krishicast.ml.evaluate import _metrics, evaluable
from krishicast.ml.features import (
    add_district_codes,
    add_weather_anomalies,
    history_features,
    season_year,
    stage_weather_features,
    weather_normals,
)

log = logging.getLogger(__name__)

FRACTIONS = (0.0, 0.25, 0.5, 0.75, 1.0)
METHODS = ("all", "enso")
# Backtest 2015-2022: filling the season with all earlier years was as good as or
# better than the 8 closest El Niño analogs at every stage, so "all" is the default.
DEFAULT_METHOD = "all"
N_ANALOGS = 8
NINO_MONTHS = 3  # El Niño state = mean Niño 3.4 over the last 3 published months
NINO_LAG_MONTHS = 1  # a month's value is published early the next month
COMPLETE_SHARE = 0.8  # a year can be an analog if 80 % of districts have its full season


# --------------------------------------------------------------------------
# Season calendar
# --------------------------------------------------------------------------


def season_months(spec: CropSpec) -> list[int]:
    """The season's months in growing order (Nov, Dec, ..., Apr for wheat)."""
    return spec.season_months


def _month_start(spec: CropSpec, year: int, month: int) -> pd.Timestamp:
    return pd.Timestamp(year + (month < spec.sowing_month), month, 1)


def season_bounds(spec: CropSpec, year: int) -> tuple[pd.Timestamp, pd.Timestamp]:
    months = season_months(spec)
    start = _month_start(spec, year, months[0])
    end = _month_start(spec, year, months[-1]) + pd.offsets.MonthEnd(0)
    return start, end


def as_of_for(spec: CropSpec, year: int, fraction: float) -> pd.Timestamp:
    """Date by which ``fraction`` of the season's months have been observed."""
    months = season_months(spec)
    k = round(fraction * len(months))
    start, _ = season_bounds(spec, year)
    if k == 0:
        return start - pd.Timedelta(days=1)
    return _month_start(spec, year, months[k - 1]) + pd.offsets.MonthEnd(0)


def season_fraction(spec: CropSpec, year: int, as_of: pd.Timestamp) -> float:
    start, end = season_bounds(spec, year)
    return float(
        np.clip((as_of - start).days + 1, 0, (end - start).days + 1) / ((end - start).days + 1)
    )


def shift_years(dates: pd.Series, years: int) -> pd.Series:
    """Same calendar day ``years`` later; 29 Feb in a non-leap target year -> NaT."""
    return pd.to_datetime(
        pd.DataFrame({"year": dates.dt.year + years, "month": dates.dt.month, "day": dates.dt.day}),
        errors="coerce",
    )


# --------------------------------------------------------------------------
# Analog years
# --------------------------------------------------------------------------


def nino_state(nino: pd.Series, as_of: pd.Timestamp) -> float:
    """Mean Niño 3.4 over the last NINO_MONTHS months published by ``as_of``.
    ``nino`` is indexed by month (pd.Period)."""
    last = as_of.to_period("M") - NINO_LAG_MONTHS
    window = pd.period_range(last - NINO_MONTHS + 1, last, freq="M")
    values = nino.reindex(window)
    return float(values.mean()) if values.notna().all() else float("nan")


def choose_analogs(
    nino: pd.Series, candidates: list[int], year: int, as_of: pd.Timestamp, k: int = N_ANALOGS
) -> tuple[list[int], float]:
    """The ``k`` candidate years whose El Niño state at the same time of year was
    closest to this year's. Falls back to all candidates if the state is unknown."""
    target = nino_state(nino, as_of)
    if np.isnan(target):
        return list(candidates), target
    dist = {}
    for a in candidates:
        state = nino_state(nino, as_of - pd.DateOffset(years=year - a))
        if not np.isnan(state):
            dist[a] = abs(state - target)
    if not dist:
        return list(candidates), target
    return sorted(dist, key=lambda a: (dist[a], -a))[:k], target


# --------------------------------------------------------------------------
# Scenarios
# --------------------------------------------------------------------------


@dataclass
class Nowcaster:
    """Holds daily weather plus, per crop, the stage-weather normals and the years
    with a complete season (analog candidates)."""

    weather: pd.DataFrame
    climate: pd.DataFrame
    crops: CropConfig
    forecast: pd.DataFrame | None = None
    normals: dict[str, pd.DataFrame] = field(default_factory=dict)
    complete_years: dict[str, list[int]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        w = self.weather.copy()
        w["date"] = pd.to_datetime(w["date"])
        w = w.sort_values(["district_id", "date"]).reset_index(drop=True)
        self.weather, self.names = add_district_codes(w)
        self.code_of = {n: i for i, n in enumerate(self.names)}
        self._season_weather: dict[str, pd.DataFrame] = {}
        for key, spec in self.crops.crops.items():
            stage = stage_weather_features(self.weather, spec, self.names)
            self.normals[key] = weather_normals(stage)
            counts = stage.groupby("year").size()
            self.complete_years[key] = sorted(
                int(y) for y in counts[counts >= COMPLETE_SHARE * counts.max()].index
            )
        nino = self.climate[self.climate["index_name"] == "nino34"]
        self.nino = pd.Series(
            nino["value"].to_numpy(),
            index=pd.PeriodIndex.from_fields(year=nino["year"], month=nino["month"], freq="M"),
        ).sort_index()
        if self.forecast is not None:
            f = self.forecast.assign(date=pd.to_datetime(self.forecast["date"]))
            f = f[f["district_id"].isin(self.code_of)]
            self.forecast = f.assign(dcode=f["district_id"].map(self.code_of).astype(int))

    def _crop_weather(self, crop: str) -> pd.DataFrame:
        """Only the season's months (cached): halves the rows every scenario filters."""
        if crop not in self._season_weather:
            months = season_months(self.crops.crops[crop])
            w = self.weather
            self._season_weather[crop] = w[w["date"].dt.month.isin(months)]
        return self._season_weather[crop]

    def scenario_weather(
        self,
        crop: str,
        districts: list[str],
        year: int,
        as_of: pd.Timestamp,
        analogs: list[int],
    ) -> tuple[pd.DataFrame, np.ndarray]:
        """Daily weather for each completed season, plus names for its district codes:
        scenario code = district code x len(analogs) + analog index, named "<id>@<year>"."""
        spec = self.crops.crops[crop]
        start, end = season_bounds(spec, year)
        codes = np.array([self.code_of[d] for d in districts if d in self.code_of])
        w = self._crop_weather(crop)
        w = w[np.isin(w["dcode"].to_numpy(), codes)]
        observed = w[(w["date"] >= start) & (w["date"] <= as_of)]
        cut, near = as_of, None
        if self.forecast is not None and as_of < end:
            f = self.forecast
            near = f[
                np.isin(f["dcode"].to_numpy(), codes) & (f["date"] > as_of) & (f["date"] <= end)
            ]
            near = near[observed.columns]
            if len(near):
                cut = near["date"].max()
        n = len(analogs)
        parts = []
        for i, a in enumerate(analogs):
            delta = year - a
            lo, hi = start - pd.DateOffset(years=delta), end - pd.DateOffset(years=delta)
            src = w[(w["date"] >= lo) & (w["date"] <= hi)]
            rest = src.assign(date=shift_years(src["date"], delta)).dropna(subset=["date"])
            rest = rest[rest["date"] > cut]
            part = pd.concat([x for x in (observed, near, rest) if x is not None])
            part = part.drop_duplicates(["dcode", "date"])
            parts.append(part.assign(dcode=part["dcode"] * n + i))
        names = np.array([f"{d}@{a}" for d in self.names for a in analogs])
        return pd.concat(parts, ignore_index=True), names

    def scenario_rows(
        self,
        base: pd.DataFrame,
        crop: str,
        year: int,
        as_of: pd.Timestamp,
        max_analog_year: int | None = None,
        method: str = DEFAULT_METHOD,
    ) -> tuple[pd.DataFrame, list[int], float]:
        """One feature row per (district, analog): ``base`` rows (history, soil,
        location) with this season's scenario weather in place of the weather columns."""
        spec = self.crops.crops[crop]
        limit = year if max_analog_year is None else max_analog_year + 1
        candidates = [a for a in self.complete_years[crop] if a < limit]
        if method == "enso":
            analogs, state = choose_analogs(self.nino, candidates, year, as_of)
        else:
            analogs, state = candidates, nino_state(self.nino, as_of)
        daily, names = self.scenario_weather(crop, list(base["district_id"]), year, as_of, analogs)
        stage = stage_weather_features(daily, spec, names)
        if stage.empty:
            start, end = season_bounds(spec, year)
            raise ValueError(
                f"Could not assemble a complete {crop} {year} season ({start.date()} to "
                f"{end.date()}) as of {as_of.date()}: weather is missing for part of it. "
                "Run `krishicast weather --recent` and check the dates."
            )
        split = stage["district_id"].str.rsplit("@", n=1, expand=True)
        stage = stage.assign(district_id=split[0], analog=split[1].astype(int), year=year)
        stage = add_weather_anomalies(stage, normals=self.normals[crop])
        prefixes = tuple(f"{s}_" for s in [*spec.stages, "season"])
        keep = [c for c in base.columns if not c.startswith(prefixes)]
        rows = base[keep].merge(stage, on=["district_id", "year"], how="inner")
        return rows, analogs, state


def summarise_scenarios(rows: pd.DataFrame, preds: np.ndarray) -> pd.DataFrame:
    """Median and spread over scenarios, one row per district."""
    df = rows[["district_id"]].assign(p=preds)
    g = df.groupby("district_id")["p"]
    return pd.DataFrame(
        {
            "nowcast": g.median(),
            "scenario_p10": g.quantile(0.1),
            "scenario_p90": g.quantile(0.9),
            "n_scenarios": g.size(),
        }
    ).reset_index()


# --------------------------------------------------------------------------
# Backtest
# --------------------------------------------------------------------------


def backtest(
    table: pd.DataFrame,
    nowcaster: Nowcaster,
    make_model,
    years: list[int],
    methods: tuple[str, ...] = (DEFAULT_METHOD,),
    fractions: tuple[float, ...] = FRACTIONS,
) -> pd.DataFrame:
    table = evaluable(table)
    out = []
    for year in years:
        test = table[table["year"] == year]
        if test.empty:
            continue
        model = make_model().fit(table[table["year"] < year])
        for crop, base in test.groupby("crop"):
            if crop not in nowcaster.crops.crops:
                continue
            spec = nowcaster.crops.crops[crop]
            for frac in fractions:
                as_of = as_of_for(spec, year, frac)
                for method in methods:
                    rows, analogs, state = nowcaster.scenario_rows(
                        base, crop, year, as_of, max_analog_year=year - 1, method=method
                    )
                    if rows.empty:
                        continue
                    summary = summarise_scenarios(rows, model.predict(rows))
                    cols = [
                        "district_id",
                        "crop",
                        "year",
                        "yield_t_ha",
                        "trend_pred",
                        "area_ha",
                        "yield_volatility",
                    ]
                    res = base[cols].merge(summary, on="district_id")
                    res["fraction"] = frac
                    res["method"] = method
                    res["as_of"] = as_of
                    res["nino_state"] = state
                    res["analogs"] = ",".join(map(str, analogs))
                    out.append(res)
        log.info("Nowcast backtest: %d done", year)
    return pd.concat(out, ignore_index=True)


def skill_by_fraction(bt: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (method, frac, crop), g in bt.groupby(["method", "fraction", "crop"]):
        rows.append({"method": method, "fraction": frac, "crop": crop, **_metrics(*_arr(g))})
    for (method, frac), g in bt.groupby(["method", "fraction"]):
        rows.append({"method": method, "fraction": frac, "crop": "all", **_metrics(*_arr(g))})
    return pd.DataFrame(rows)


def _arr(g: pd.DataFrame):
    return (
        g["yield_t_ha"].to_numpy(float),
        g["nowcast"].to_numpy(float),
        g["trend_pred"].to_numpy(float),
        g["area_ha"].to_numpy(float),
    )


def calibrated_ranges(bt: pd.DataFrame, target_years: list[int]) -> pd.DataFrame:
    """80 % ranges per season stage, each year calibrated on the 6 years before it."""
    from krishicast.ml.intervals import rolling_intervals

    parts = []
    for (method, frac), g in bt.groupby(["method", "fraction"]):
        g = g.rename(columns={"nowcast": "pred"})
        r = rolling_intervals(g, [y for y in target_years if y in set(g["year"])])
        parts.append(r.assign(method=method, fraction=frac))
    return pd.concat(parts, ignore_index=True)


def to_markdown(skill: pd.DataFrame, ranges: pd.DataFrame, years: list[int]) -> str:
    lines = [
        f"## In-season nowcast, test years {years[0]}-{years[-1]}",
        "",
        "Each year is nowcast by a model trained only on earlier years, at 0-100 % of",
        "each crop's season observed; the rest of the season is filled with weather from",
        "earlier years (`enso`: the 8 closest in El Niño state; `all`: every earlier year).",
        "",
        "| method | season observed | RMSE (t/ha) | skill vs trend | variation explained "
        "| 80% range coverage | range width (t/ha) |",
        "|---|---|---|---|---|---|---|",
    ]
    cov = (
        ranges.assign(
            inside=(ranges["yield_t_ha"] >= ranges["lower"])
            & (ranges["yield_t_ha"] <= ranges["upper"]),
            width=ranges["upper"] - ranges["lower"],
        )
        .groupby(["method", "fraction"])[["inside", "width"]]
        .mean()
    )
    allrows = skill[skill["crop"] == "all"].sort_values(["method", "fraction"])
    for r in allrows.itertuples():
        c = cov.loc[(r.method, r.fraction)] if (r.method, r.fraction) in cov.index else None
        lines.append(
            f"| {r.method} | {r.fraction:.0%} | {r.rmse_t_ha:.3f} | {r.skill_vs_trend:.1%} | "
            f"{r.var_explained:.1%} | "
            + (f"{c['inside']:.1%} | {c['width']:.2f} |" if c is not None else "- | - |")
        )
    lines += ["", "### By crop (skill vs trend)", ""]
    pivot = skill[skill["crop"] != "all"].pivot_table(
        index=["method", "crop"], columns="fraction", values="skill_vs_trend"
    )
    lines.append("| method | crop | " + " | ".join(f"{f:.0%}" for f in pivot.columns) + " |")
    lines.append("|---|---|" + "---|" * len(pivot.columns))
    for (method, crop), r in pivot.iterrows():
        lines.append(f"| {method} | {crop} | " + " | ".join(f"{v:.1%}" for v in r) + " |")
    return "\n".join(lines) + "\n"


def _load(rain_source: str | None = None):
    """Processed data with the same rainfall source the model was trained on."""
    from krishicast.config import get_settings, load_crop_config
    from krishicast.ml import io
    from krishicast.ml.features import use_imd_rainfall

    settings = get_settings()
    table = pd.read_parquet(settings.processed_dir / "features.parquet")
    if rain_source is None and "rain_source" in table:
        rain_source = str(table["rain_source"].iloc[0])
    data = io.load_processed(settings.processed_dir)
    weather = data["weather"]
    if rain_source == "imd" and data["rain_imd"] is not None:
        weather = use_imd_rainfall(weather, data["rain_imd"])
    fpath = settings.processed_dir / "weather_forecast.parquet"
    forecast = pd.read_parquet(fpath) if fpath.exists() else None
    return data, weather, forecast, table, load_crop_config()


def run_backtest(
    n_test_years: int = 8,
    compare: bool = False,
    reuse: bool = False,
    reports_dir: Path | None = None,
    models_dir: Path | None = None,
) -> pd.DataFrame:
    """``reuse=True`` rewrites the reports and range multipliers from the saved
    ``reports/nowcast_backtest.parquet`` instead of re-running (seconds, not minutes)."""
    from krishicast.ml.intervals import CALIBRATION_YEARS, calibrate
    from krishicast.ml.models import default_model
    from krishicast.ml.train import MODELS_DIR, REPORTS_DIR, default_test_years

    reports_dir = reports_dir or REPORTS_DIR
    models_dir = models_dir or MODELS_DIR
    saved = reports_dir / "nowcast_backtest.parquet"
    if reuse:
        if not saved.exists():
            raise FileNotFoundError(f"{saved} not found; run without --reuse first.")
        bt = pd.read_parquet(saved)
        all_years = sorted(bt["year"].unique())
        test_years = all_years[-n_test_years:]
    else:
        data, weather, _, table, crops = _load()
        crops = CropConfig(
            {k: v for k, v in crops.crops.items() if k in set(table["crop"])}, crops.bale_tonnes
        )
        nc = Nowcaster(weather, data["climate"], crops)  # no live forecast in a backtest
        test_years = default_test_years(table, n_test_years)
        years = list(range(test_years[0] - CALIBRATION_YEARS, test_years[-1] + 1))
        methods = METHODS if compare else (DEFAULT_METHOD,)
        bt = backtest(table, nc, default_model, years, methods)
    skill = skill_by_fraction(bt[bt["year"].isin(test_years)])
    ranges = calibrated_ranges(bt, test_years)

    reports_dir.mkdir(parents=True, exist_ok=True)
    if not reuse:
        bt.to_parquet(saved, index=False)
    skill.to_csv(reports_dir / "nowcast_skill.csv", index=False)
    (reports_dir / "nowcast.md").write_text(to_markdown(skill, ranges, test_years))

    # Range multipliers for live nowcasts, per season stage, from the latest 6 years.
    # Range multipliers for each method that was backtested (live uses the one asked for).
    quantiles = {}
    for method, bm in bt.groupby("method"):
        latest = bm[bm["year"] > test_years[-1] - CALIBRATION_YEARS]
        quantiles[method] = {
            f"{frac:.2f}": {
                k: list(v) for k, v in calibrate(g.rename(columns={"nowcast": "pred"})).items()
            }
            for frac, g in latest.groupby("fraction")
        }
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / "nowcast.json").write_text(
        json.dumps(
            {"n_analogs": N_ANALOGS, "fractions": list(FRACTIONS), "quantiles": quantiles}, indent=2
        )
    )
    return skill[skill["crop"] == "all"].reset_index(drop=True)


# --------------------------------------------------------------------------
# Live nowcast
# --------------------------------------------------------------------------


def live_base_rows(
    table: pd.DataFrame, yields: pd.DataFrame, crop: str, year: int, lag: int = 1
) -> pd.DataFrame:
    """Feature rows for a season with no yields yet: history from yields up to
    ``year - lag`` (the same lag the model was trained with), soil and location
    from each district's latest row."""
    tc = table[table["crop"] == crop]
    yc = yields[(yields["crop"] == crop) & (yields["year"] <= year - lag)]
    if yc.empty:
        raise ValueError(f"No {crop} yields up to {year - lag}.")
    latest = int(yc["year"].max())
    recent = yc[yc["year"] >= latest - 2]["district_id"].unique()
    yc = yc[yc["district_id"].isin(recent)]
    placeholder = pd.DataFrame(
        {"district_id": recent, "crop": crop, "year": year, "yield_t_ha": np.nan, "area_ha": np.nan}
    )
    hist = history_features(pd.concat([yc, placeholder], ignore_index=True), lag=lag)
    hist = hist[hist["year"] == year]
    static_drop = set(hist.columns) - {"district_id"} | {
        "yield_t_ha",
        "yield_anomaly",
        "area_ha",
        "production_t",
        "quality_flag",
    }
    static = tc.sort_values("year").groupby("district_id").tail(1)
    static = static[[c for c in static.columns if c not in static_drop]]
    out = hist.merge(static, on="district_id", how="inner").dropna(subset=["trend_pred"])
    return out.assign(history_lag=lag)


@dataclass
class LiveContext:
    """Everything a live nowcast needs, loaded once (publishing loops over crops)."""

    model: object
    data: dict
    weather: pd.DataFrame
    forecast: pd.DataFrame | None
    table: pd.DataFrame
    crops: CropConfig
    models_dir: Path

    @classmethod
    def load(cls, models_dir: Path | None = None) -> LiveContext:
        from krishicast.ml.models import SavedLightGBM
        from krishicast.ml.train import MODELS_DIR

        models_dir = models_dir or MODELS_DIR
        model = SavedLightGBM.load(models_dir)
        data, weather, forecast, table, crops = _load(model.meta.get("rain_source"))
        weather["date"] = pd.to_datetime(weather["date"])
        return cls(model, data, weather, forecast, table, crops, models_dir)

    def default_as_of(self) -> pd.Timestamp:
        """Latest day that 90 % of districts have observations for."""
        last = self.weather.groupby("district_id")["date"].max().sort_values()
        return last.iloc[int(0.1 * (len(last) - 1))]


def live_nowcast(
    ctx: LiveContext,
    crop: str,
    district: str | None = None,
    as_of: str | pd.Timestamp | None = None,
    year: int | None = None,
    method: str = DEFAULT_METHOD,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(one row per district, the scenario feature rows behind it)."""
    from krishicast.ml.intervals import apply_intervals

    if crop not in ctx.crops.crops:
        raise ValueError(f"Unknown crop {crop!r}; choose from {sorted(ctx.crops.crops)}")
    if method not in METHODS:
        raise ValueError(f"method must be one of {METHODS}")
    spec = ctx.crops.crops[crop]
    as_of_ts = ctx.default_as_of() if as_of is None else pd.Timestamp(as_of)
    year = year or int(season_year(pd.Series([as_of_ts]), spec).iloc[0])

    lag = int(ctx.model.meta.get("history_lag", 1))
    yields = ctx.data["yields"]
    base = live_base_rows(ctx.table, yields, crop, year, lag=lag)
    latest = int(yields.loc[yields["crop"] == crop, "year"].max())
    if latest < year - lag:
        log.warning(
            "Latest %s yields are from %d but the model expects yields up to %d "
            "(trained with a %d-year lag); rebuild features with --history-lag %d.",
            crop,
            latest,
            year - lag,
            lag,
            year - latest,
        )
    if district:
        base = base[base["district_id"] == district]
        if base.empty:
            raise ValueError(f"No history for {district} / {crop}; check the id and crop.")
    nc = Nowcaster(
        ctx.weather,
        ctx.data["climate"],
        CropConfig({crop: spec}, ctx.crops.bale_tonnes),
        forecast=ctx.forecast,
    )
    rows, analogs, state = nc.scenario_rows(base, crop, year, as_of_ts, method=method)
    summary = summarise_scenarios(rows, ctx.model.predict(rows))
    cols = [
        "district_id",
        "state",
        "crop",
        "year",
        "trend_pred",
        "yield_volatility",
        "yield_lag1",
        "area_lag1_log",
    ]
    res = base[cols].merge(summary, on="district_id")

    frac = season_fraction(spec, year, as_of_ts)
    qpath = ctx.models_dir / "nowcast.json"
    if qpath.exists():
        saved = json.loads(qpath.read_text())["quantiles"]
        # Older files held one method's multipliers directly; newer ones, one per method.
        q = saved.get(method) or saved.get(DEFAULT_METHOD) or saved
        if not all(k.replace(".", "").isdigit() for k in q):
            q = next(iter(saved.values()))
        nearest = min(q, key=lambda k: abs(float(k) - frac))
        res = apply_intervals(
            res.assign(pred=res["nowcast"]), {k: tuple(v) for k, v in q[nearest].items()}
        )
        res = res.drop(columns="pred")
    res["as_of"] = as_of_ts.date()
    res["season_observed"] = round(frac, 2)
    res["nino_state"] = state
    res["analogs"] = ",".join(map(str, analogs))
    res["method"] = method
    res["latest_yield_year"] = latest
    res["history_lag"] = lag
    res["change_vs_trend_pct"] = (res["nowcast"] / res["trend_pred"] - 1) * 100
    return res.sort_values("change_vs_trend_pct").reset_index(drop=True), rows


def run_live(
    crop: str,
    district: str | None = None,
    as_of: str | None = None,
    year: int | None = None,
    method: str = DEFAULT_METHOD,
    models_dir: Path | None = None,
    reports_dir: Path | None = None,
) -> pd.DataFrame:
    from krishicast.ml.train import REPORTS_DIR

    reports_dir = reports_dir or REPORTS_DIR
    ctx = LiveContext.load(models_dir)
    res, _ = live_nowcast(ctx, crop, district=district, as_of=as_of, year=year, method=method)
    reports_dir.mkdir(parents=True, exist_ok=True)
    res.to_csv(reports_dir / f"nowcast_{crop}_{int(res['year'].iloc[0])}.csv", index=False)
    return res

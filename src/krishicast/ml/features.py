"""Build the model's feature table: one row per district x crop x season year.

Feature groups
--------------
* **Growth-stage weather** - daily weather summarised over each crop's sowing,
  vegetative, flowering and grain-fill months (``config/crops.yaml``): rainfall,
  mean Tmax/Tmin, growing degree days, heat-stress days, longest dry spell,
  radiation, humidity and root-zone soil wetness - both as raw values and
  relative to the district's normal (``_pct`` for rain, ``_anom`` otherwise).
* **Climate drivers** - El Nino (Nino 3.4) before sowing (Apr-May) and over the
  monsoon (Jun-Sep), Oct-Dec for rabi crops; Indian Ocean Dipole over Jun-Sep.
* **Soil** - district-average topsoil properties.
* **History** - last year's yield, the previous 5-year mean and a linear trend
  fitted on *earlier years only*, so nothing from the target year or later leaks in.
* **Location** - state, latitude, longitude.

This version describes a *whole* season (an end-of-season model). The in-season
nowcast, which only sees weather up to a given date, builds on the same
functions with a cut-off date.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd

from krishicast.config import CropConfig, CropSpec, get_settings, load_crop_config

log = logging.getLogger(__name__)

DRY_DAY_MM = 1.0
MIN_TREND_YEARS = 5
TREND_WINDOW_YEARS = 15

# Each district's "normal" weather is taken from these seasons only. They end
# before the evaluation years, so test-year weather never shapes the normals.
BASELINE_YEARS = (1997, 2014)
PRECIP_FLOOR_MM = 20.0  # avoids dividing by ~0 for very dry months

WEATHER_VARS = ["tmax", "tmin", "precip", "radiation", "rh", "soil_wetness"]


# --------------------------------------------------------------------------
# Growth-stage weather
# --------------------------------------------------------------------------


def season_year(dates: pd.Series, spec: CropSpec) -> pd.Series:
    """The season a date belongs to: months before the sowing month count towards
    the season sown the previous year (January wheat belongs to the November sowing)."""
    return dates.dt.year - (dates.dt.month < spec.sowing_month).astype(int)


def _longest_dry_spell(keys: pd.Series, precip: pd.Series) -> pd.Series:
    """Longest run of consecutive dry days for each key. Rows must be sorted by
    key, then date, so each key's days are contiguous."""
    dry = (precip < DRY_DAY_MM).to_numpy()
    k = keys.to_numpy()
    new_run = np.ones(len(k), dtype=bool)
    new_run[1:] = (~dry[1:]) | (~dry[:-1]) | (k[1:] != k[:-1])
    run_id = np.cumsum(new_run)
    runs = pd.DataFrame({"key": k, "run": run_id, "dry": dry})
    lengths = runs[runs["dry"]].groupby(["key", "run"]).size()
    longest = lengths.groupby(level="key").max()
    return longest.reindex(pd.unique(k), fill_value=0)


def add_district_codes(weather: pd.DataFrame) -> tuple[pd.DataFrame, np.ndarray]:
    """Integer codes for district ids: grouping on ints is far faster than on strings
    for the ~8.6M daily rows."""
    codes, names = pd.factorize(weather["district_id"])
    return weather.assign(dcode=codes), np.asarray(names)


def stage_weather_features(
    weather: pd.DataFrame, spec: CropSpec, names: np.ndarray | None = None
) -> pd.DataFrame:
    """Per (district_id, year) weather summaries for each growth stage of one crop,
    plus whole-season totals. Columns are named ``<stage>_<feature>``."""
    if "dcode" not in weather:
        weather, names = add_district_codes(weather)
    w = weather.sort_values(["dcode", "date"])
    month = w["date"].dt.month.to_numpy()
    year = season_year(w["date"], spec).to_numpy()
    tmax, tmin = w["tmax"].to_numpy(), w["tmin"].to_numpy()
    base = pd.DataFrame(
        {
            "key": w["dcode"].to_numpy().astype(np.int64) * 10_000 + year,
            "precip": w["precip"].to_numpy(),
            "tmax": tmax,
            "tmin": tmin,
            "gdd": np.clip((tmax + tmin) / 2 - spec.gdd_base_c, 0, None),
            "hot": (tmax > spec.heat_threshold_c).astype("float32"),
            "radiation": w["radiation"].to_numpy(),
            "rh": w["rh"].to_numpy(),
            "soil_wetness": w["soil_wetness"].to_numpy(),
        }
    )

    stages = dict(spec.stages)
    stages["season"] = tuple(sorted({m for ms in spec.stages.values() for m in ms}))
    frames = []
    for stage, months in stages.items():
        part = base[np.isin(month, months)]
        grouped = part.groupby("key", sort=False)
        agg = pd.DataFrame(
            {
                "precip_mm": grouped["precip"].sum(min_count=1),
                "tmax_mean": grouped["tmax"].mean(),
                "tmin_mean": grouped["tmin"].mean(),
                "gdd": grouped["gdd"].sum(min_count=1),
                "hot_days": grouped["hot"].sum(min_count=1),
                "radiation_mean": grouped["radiation"].mean(),
                "rh_mean": grouped["rh"].mean(),
                "soil_wetness_mean": grouped["soil_wetness"].mean(),
                "days": grouped.size(),
            }
        )
        agg["dry_spell_max"] = _longest_dry_spell(part["key"], part["precip"])
        # Drop incomplete windows (e.g. the season still under way at the data's end).
        agg = agg[agg["days"] >= 0.9 * _expected_days(months)].drop(columns="days")
        agg.columns = [f"{stage}_{c}" for c in agg.columns]
        frames.append(agg)

    out = pd.concat(frames, axis=1, join="inner")
    keys = out.index.to_numpy()
    out.insert(0, "district_id", names[keys // 10_000])
    out.insert(1, "year", (keys % 10_000).astype(int))
    return out.reset_index(drop=True)


def weather_normals(
    stage: pd.DataFrame, baseline_years: tuple[int, int] = BASELINE_YEARS
) -> pd.DataFrame:
    """Each district's mean stage weather over ``baseline_years`` (index: district_id).

    Sorted and averaged in float64, so the result does not depend on row order or the
    pandas version: averaging float32 columns can differ in the last digits between
    platforms, which is enough to tip a district across a tree split."""
    cols = [c for c in stage.columns if c not in NON_WEATHER_COLUMNS]
    lo, hi = baseline_years
    base = stage[(stage["year"] >= lo) & (stage["year"] <= hi)]
    base = base.sort_values(["district_id", "year"])
    values = base[cols].astype("float64").assign(district_id=base["district_id"].to_numpy())
    return values.groupby("district_id", sort=True)[cols].mean()


NON_WEATHER_COLUMNS = ("district_id", "year", "analog")


def add_weather_anomalies(
    stage: pd.DataFrame,
    baseline_years: tuple[int, int] = BASELINE_YEARS,
    normals: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Express each stage-weather feature relative to the district's own normal.

    600 mm of monsoon rain is a drought in Kerala and a wet year in Rajasthan, so
    raw amounts mean different things in every district. Two forms are added:

    * rainfall: ``<col>_pct``, the percentage above or below normal
    * everything else: ``<col>_anom``, the difference from normal (degrees,
      days, MJ/m2, ...)

    "Normal" is the district's mean over ``baseline_years``. It uses weather
    only (never yields), so it cannot leak the target.

    Columns besides the stage weather (``NON_WEATHER_COLUMNS``) are passed through.
    """
    feature_cols = [c for c in stage.columns if c not in NON_WEATHER_COLUMNS]
    if normals is None:  # pass stored normals to score new seasons (the nowcast does)
        normals = weather_normals(stage, baseline_years)
    aligned = normals.reindex(columns=feature_cols).reindex(stage["district_id"]).to_numpy()
    values = stage[feature_cols].to_numpy(dtype="float64")
    new = {}
    for j, col in enumerate(feature_cols):
        if col.endswith("precip_mm"):
            new[f"{col}_pct"] = (
                values[:, j] / np.maximum(aligned[:, j], PRECIP_FLOOR_MM) - 1
            ) * 100
        else:
            new[f"{col}_anom"] = values[:, j] - aligned[:, j]
    return pd.concat([stage, pd.DataFrame(new, index=stage.index)], axis=1)


def _expected_days(months: tuple[int, ...]) -> float:
    days_in_month = [31, 28.25, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    return sum(days_in_month[m - 1] for m in months)


# --------------------------------------------------------------------------
# Climate drivers
# --------------------------------------------------------------------------


def climate_features(climate: pd.DataFrame, years: range) -> pd.DataFrame:
    """Season-level El Nino / IOD summaries for each season year."""
    pivot = climate.pivot_table(index=["year", "month"], columns="index_name", values="value")

    def window(index_name: str, months: list[int], year_offset: int = 0) -> pd.Series:
        values = {}
        for y in years:
            keys = [(y + year_offset, m) for m in months]
            vals = [pivot.at[k, index_name] for k in keys if k in pivot.index]
            vals = [v for v in vals if pd.notna(v)]
            values[y] = np.mean(vals) if len(vals) == len(months) else np.nan
        return pd.Series(values)

    out = pd.DataFrame(index=list(years))
    if "nino34" in pivot:
        out["nino34_amj"] = window("nino34", [4, 5, 6])
        out["nino34_jjas"] = window("nino34", [6, 7, 8, 9])
        out["nino34_ond"] = window("nino34", [10, 11, 12])
    if "dmi" in pivot:
        out["dmi_jjas"] = window("dmi", [6, 7, 8, 9])
        out["dmi_son"] = window("dmi", [9, 10, 11])
    out.index.name = "year"
    return out.reset_index()


# --------------------------------------------------------------------------
# Yield history (leakage-free)
# --------------------------------------------------------------------------


def history_features(yields: pd.DataFrame, lag: int = 1) -> pd.DataFrame:
    """For each district-crop-year, features computed from *earlier* years only.

    ``lag`` is how many years official yields trail the season: with ``lag=3`` a
    2026 forecast may only use yields up to 2023, as a real forecaster would. The
    same lag is used for training, the backtest and live forecasts, so the scores
    describe the situation the live forecast is really in.

    * ``yield_lag1``: the yield ``lag`` years earlier, the latest one published
      (NaN if that year is missing). With ``lag=1``, last year's yield.
    * ``yield_mean5``: mean of the up to 5 latest published years
    * ``trend_pred``: a linear trend fitted on up to 15 published years and
      extended to this year (needs at least 5 years)
    * ``area_lag1_log``: log of the sown area in the latest published year
    * ``yield_volatility``: how much the district's yields scatter around that
      trend (std of residuals / mean yield). Not a model input: it scales the
      prediction ranges, so volatile districts get wider ones.
    """
    if lag < 1:
        raise ValueError("lag must be at least 1 (this year's yield is the target)")
    rows = []
    for (did, crop), g in yields.sort_values("year").groupby(["district_id", "crop"]):
        years = g["year"].to_numpy()
        values = g["yield_t_ha"].to_numpy()
        areas = g["area_ha"].to_numpy()
        by_year = dict(zip(years, range(len(years)), strict=True))
        for year in years:
            published = years <= year - lag
            py, pv = years[published], values[published]
            ok = ~np.isnan(pv)
            py, pv = py[ok], pv[ok]
            j = by_year.get(year - lag)
            lag1 = values[j] if j is not None else np.nan
            area_lag1 = areas[j] if j is not None else np.nan
            mean5 = pv[-5:].mean() if len(pv) else np.nan
            trend = volatility = np.nan
            recent = py > year - lag - TREND_WINDOW_YEARS
            if recent.sum() >= MIN_TREND_YEARS:
                slope, intercept = np.polyfit(py[recent], pv[recent], 1)
                trend = slope * year + intercept
                resid = pv[recent] - (slope * py[recent] + intercept)
                volatility = resid.std(ddof=2) / max(pv[recent].mean(), 1e-6)
            rows.append(
                (did, crop, year, lag1, mean5, trend, np.log1p(area_lag1), len(pv), volatility)
            )
    return pd.DataFrame(
        rows,
        columns=[
            "district_id",
            "crop",
            "year",
            "yield_lag1",
            "yield_mean5",
            "trend_pred",
            "area_lag1_log",
            "n_past_years",
            "yield_volatility",
        ],
    )


# --------------------------------------------------------------------------
# Assembly
# --------------------------------------------------------------------------


def use_imd_rainfall(weather: pd.DataFrame, rain_imd: pd.DataFrame) -> pd.DataFrame:
    """Replace NASA POWER rainfall with IMD gridded rainfall where IMD has a value.

    Districts or days IMD does not cover (islands outside its mainland grid) keep
    the POWER value, so no district loses its rainfall features.
    """
    rain = rain_imd[["district_id", "date", "precip_imd"]].copy()
    rain["date"] = pd.to_datetime(rain["date"])
    merged = weather.merge(rain, on=["district_id", "date"], how="left")
    merged["precip"] = merged["precip_imd"].fillna(merged["precip"]).astype("float32")
    share = merged["precip_imd"].notna().mean()
    log.info("Rainfall: IMD for %.1f%% of district-days, NASA POWER for the rest", share * 100)
    return merged.drop(columns="precip_imd")


def imd_missing_years(rain_imd: pd.DataFrame, years: range, min_days: int = 300) -> list[int]:
    """Years in ``years`` for which IMD rainfall is incomplete. Mixing rainfall
    sources across years would let the model learn on one source and be tested on
    another, so IMD is only used when every year is covered."""
    dates = pd.to_datetime(rain_imd["date"]).drop_duplicates()
    per_year = dates.groupby(dates.dt.year).size()
    today = pd.Timestamp.today()
    missing = []
    for y in years:
        # The current year can't have 300 days yet; require days up to ~a week ago.
        needed = min_days if y < today.year else max(0, today.dayofyear - 10)
        if per_year.get(y, 0) < needed:
            missing.append(y)
    return missing


def build_feature_table(
    yields: pd.DataFrame,
    weather: pd.DataFrame,
    climate: pd.DataFrame,
    soil: pd.DataFrame,
    districts: pd.DataFrame,
    crops: CropConfig,
    history_lag: int = 1,
) -> pd.DataFrame:
    weather = weather.copy()
    weather["date"] = pd.to_datetime(weather["date"])
    weather, names = add_district_codes(weather)
    history = history_features(yields, lag=history_lag)

    parts = []
    for key, spec in crops.crops.items():
        y = yields[yields["crop"] == key]
        if y.empty:
            continue
        stage = add_weather_anomalies(stage_weather_features(weather, spec, names))
        part = y.merge(stage, on=["district_id", "year"], how="left").assign(crop=key)
        parts.append(part)
        log.info("Features: %s, %d rows", key, len(part))
    table = pd.concat(parts, ignore_index=True)

    years = range(int(table["year"].min()), int(table["year"].max()) + 1)
    table = table.merge(climate_features(climate, years), on="year", how="left")
    table = table.merge(history, on=["district_id", "crop", "year"], how="left")
    table = table.merge(soil, on="district_id", how="left")
    table = table.merge(districts[["district_id", "state", "lat", "lon"]], on="district_id")

    # The target the models learn: departure from the district's own trend.
    table["yield_anomaly"] = table["yield_t_ha"] - table["trend_pred"]
    table["history_lag"] = history_lag
    first = ["district_id", "state", "crop", "year", "yield_t_ha", "yield_anomaly", "trend_pred"]
    rest = [c for c in table.columns if c not in first]
    return table[first + rest].sort_values(["crop", "district_id", "year"]).reset_index(drop=True)


def fill_missing_soil(soil: pd.DataFrame, districts: pd.DataFrame, k: int = 3) -> pd.DataFrame:
    """Fill districts without soil data with the mean of their k nearest neighbours."""
    merged = districts[["district_id", "lat", "lon"]].merge(soil, on="district_id", how="left")
    cols = [c for c in soil.columns if c != "district_id"]
    have = merged.dropna(subset=cols, how="all")
    for i in merged.index[merged[cols].isna().all(axis=1)]:
        d = (have["lat"] - merged.at[i, "lat"]) ** 2 + (have["lon"] - merged.at[i, "lon"]) ** 2
        merged.loc[i, cols] = have.loc[d.nsmallest(k).index, cols].mean()
    return merged[["district_id", *cols]]


def auto_history_lag(yields: pd.DataFrame, today: pd.Timestamp | None = None) -> int:
    """The delay a live forecast faces now: this year minus the oldest of the crops'
    latest yield years (e.g. 2026 - 2022 = 4)."""
    today = today or pd.Timestamp.today()
    latest = yields.groupby("crop")["year"].max().min()
    return max(1, int(today.year - latest))


def run(
    drop_suspect: bool = False, rain: str = "auto", history_lag: int | None = None
) -> pd.DataFrame:
    """``rain``: "imd" (IMD gridded rainfall), "power" (NASA POWER) or "auto"
    (IMD when its file exists). ``history_lag``: years official yields trail the
    season (None: worked out from the data, see :func:`auto_history_lag`)."""
    from krishicast.ml import io

    settings = get_settings()
    data = io.load_processed(settings.processed_dir)
    yields = data["yields"]
    if drop_suspect and "quality_flag" in yields:
        yields = yields[yields["quality_flag"] != "suspect_low"]
    weather = data["weather"]
    source = "power"
    if rain in ("imd", "auto"):
        rain_imd = data["rain_imd"]
        years = range(int(yields["year"].min()), int(yields["year"].max()) + 2)
        missing = imd_missing_years(rain_imd, years) if rain_imd is not None else list(years)
        if not missing:
            weather, source = use_imd_rainfall(weather, rain_imd), "imd"
        elif rain == "imd":
            raise FileNotFoundError(
                f"IMD rainfall is incomplete for {missing}; run `krishicast rain` until "
                "every year is downloaded."
            )
        elif rain_imd is not None:
            log.warning(
                "IMD rainfall incomplete for %s; using NASA POWER rainfall for all years so "
                "the source does not change between training and test years.",
                missing,
            )
    soil = fill_missing_soil(data["soil"], data["districts"])
    if history_lag is None:
        history_lag = auto_history_lag(yields)
    log.info(
        "Yield history lag: %d year(s) (forecasts use yields up to year - %d)",
        history_lag,
        history_lag,
    )
    table = build_feature_table(
        yields,
        weather,
        data["climate"],
        soil,
        data["districts"],
        load_crop_config(),
        history_lag=history_lag,
    )
    table["rain_source"] = source
    out = settings.processed_dir / "features.parquet"
    table.to_parquet(out, index=False)
    log.info("Saved %d rows x %d columns to %s", len(table), table.shape[1], Path(out).name)
    return table

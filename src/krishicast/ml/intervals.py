"""Calibrated prediction ranges: "2.1-2.7 t/ha, 80 %" that are right 80 % of the time.

Method: split conformal prediction on the model's own out-of-sample errors.

1. Every year from ``first_test - CALIBRATION_YEARS`` on is predicted by a model
   trained only on earlier years (the same rolling scheme as the evaluation).
2. Each error is scaled by how volatile that district's yields are:
   ``r = (actual - predicted) / (trend x volatility)``. Volatile, rain-fed
   districts therefore get wider ranges than steady irrigated ones.
3. For a target year Y, the 10th and 90th percentiles of ``r`` over the previous
   6 years (per crop) set the range: ``predicted + q x trend x volatility``.
   Using separate lower and upper percentiles lets ranges be lopsided: droughts
   pull yields down further than good years push them up.
4. Coverage is then *measured* on 2015-2022: if 80 % ranges contain about 80 % of
   actual yields, they are calibrated.

Only errors from years before Y are used for Y, so the check is honest.
"""

from __future__ import annotations

import json
import logging
import math
from pathlib import Path

import numpy as np
import pandas as pd

from krishicast.ml.evaluate import rolling_predictions
from krishicast.ml.models import MIN_TREND, default_model

log = logging.getLogger(__name__)

COVERAGE = 0.80
CALIBRATION_YEARS = 6
VOLATILITY_FLOOR = 0.03
MIN_RESIDUALS_PER_CROP = 50


def interval_scale(df: pd.DataFrame) -> pd.Series:
    """Size of a 'typical' error for each row, in t/ha."""
    vol = df["yield_volatility"].copy()
    vol = vol.fillna(vol.groupby(df["crop"]).transform("median")).fillna(vol.median())
    return df["trend_pred"].clip(lower=MIN_TREND) * vol.clip(lower=VOLATILITY_FLOOR).fillna(0.15)


def _quantile(values: np.ndarray, level: float) -> float:
    """Conformal quantile with the finite-sample correction ceil((n+1) level) / n."""
    n = len(values)
    corrected = (
        min(1.0, math.ceil((n + 1) * level) / n)
        if level > 0.5
        else (max(0.0, math.floor((n + 1) * level) / n))
    )
    return float(np.quantile(values, corrected))


def calibrate(preds: pd.DataFrame, coverage: float = COVERAGE) -> dict[str, tuple[float, float]]:
    """Lower/upper multipliers per crop (plus 'all' as a fallback for thin crops)."""
    tail = (1 - coverage) / 2
    r = (preds["yield_t_ha"] - preds["pred"]) / interval_scale(preds)
    r = r.replace([np.inf, -np.inf], np.nan)
    out = {
        "all": (_quantile(r.dropna().to_numpy(), tail), _quantile(r.dropna().to_numpy(), 1 - tail))
    }
    for crop, rc in r.groupby(preds["crop"]):
        rc = rc.dropna().to_numpy()
        if len(rc) >= MIN_RESIDUALS_PER_CROP:
            out[crop] = (_quantile(rc, tail), _quantile(rc, 1 - tail))
    return out


def apply_intervals(rows: pd.DataFrame, quantiles: dict[str, tuple[float, float]]) -> pd.DataFrame:
    rows = rows.copy()
    lo = rows["crop"].map(lambda c: quantiles.get(c, quantiles["all"])[0])
    hi = rows["crop"].map(lambda c: quantiles.get(c, quantiles["all"])[1])
    scale = interval_scale(rows)
    rows["lower"] = (rows["pred"] + lo * scale).clip(lower=0)
    rows["upper"] = rows["pred"] + hi * scale
    return rows


def rolling_intervals(
    preds: pd.DataFrame, target_years: list[int], coverage: float = COVERAGE
) -> pd.DataFrame:
    """Ranges for each target year, calibrated only on errors from earlier years."""
    out = []
    for year in target_years:
        calib = preds[(preds["year"] < year) & (preds["year"] >= year - CALIBRATION_YEARS)]
        if calib.empty:
            continue
        out.append(apply_intervals(preds[preds["year"] == year], calibrate(calib, coverage)))
    return pd.concat(out, ignore_index=True)


def coverage_table(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    def summarise(g: pd.DataFrame) -> pd.Series:
        inside = (g["yield_t_ha"] >= g["lower"]) & (g["yield_t_ha"] <= g["upper"])
        width = g["upper"] - g["lower"]
        return pd.Series(
            {
                "n": len(g),
                "coverage": inside.mean(),
                "below_range": (g["yield_t_ha"] < g["lower"]).mean(),
                "above_range": (g["yield_t_ha"] > g["upper"]).mean(),
                "mean_width_t_ha": width.mean(),
                "mean_width_pct": (width / g["pred"].clip(lower=MIN_TREND)).mean() * 100,
            }
        )

    rows = [summarise(g).rename(crop) for crop, g in df.groupby("crop")]
    rows.append(summarise(df).rename("all"))
    by_year = df.groupby("year").apply(summarise, include_groups=False)
    table = pd.DataFrame(rows)
    table.index.name = "crop"
    return table, by_year


def to_markdown(table: pd.DataFrame, by_year: pd.DataFrame, years: list[int]) -> str:
    def md(t: pd.DataFrame, key: str) -> list[str]:
        cols = list(t.columns)
        lines = [f"| {key} | " + " | ".join(cols) + " |", "|---|" + "---|" * len(cols)]
        for idx, row in t.iterrows():
            cells = [f"{int(v)}" if c == "n" else f"{v:.3f}" for c, v in row.items()]
            lines.append(f"| {idx} | " + " | ".join(cells) + " |")
        return lines

    head = [
        f"## Prediction ranges: target {COVERAGE:.0%}, test years {years[0]}-{years[-1]}",
        "",
        "Each year's ranges are calibrated only on errors from the 6 years before it. "
        "`coverage` is the share of actual yields that fell inside their range.",
        "",
    ]
    return (
        "\n".join(head + md(table, "crop") + ["", "### By year", ""] + md(by_year, "year")) + "\n"
    )


def run(
    n_test_years: int = 8, reports_dir: Path | None = None, models_dir: Path | None = None
) -> pd.DataFrame:
    from krishicast.config import get_settings
    from krishicast.ml.train import MODELS_DIR, REPORTS_DIR, default_test_years

    reports_dir = reports_dir or REPORTS_DIR
    models_dir = models_dir or MODELS_DIR
    table = pd.read_parquet(get_settings().processed_dir / "features.parquet")
    test_years = default_test_years(table, n_test_years)
    years = list(range(test_years[0] - CALIBRATION_YEARS, test_years[-1] + 1))
    log.info("Predicting %d-%d year by year for calibration and testing", years[0], years[-1])
    preds = rolling_predictions(table, default_model, years)
    ranged = rolling_intervals(preds, test_years)
    summary, by_year = coverage_table(ranged)

    reports_dir.mkdir(parents=True, exist_ok=True)
    ranged.to_parquet(reports_dir / "predictions_with_ranges.parquet", index=False)
    (reports_dir / "intervals.md").write_text(to_markdown(summary, by_year, test_years))

    # Multipliers for live forecasts: calibrated on the most recent 6 years.
    latest = preds[preds["year"] > test_years[-1] - CALIBRATION_YEARS]
    quantiles = calibrate(latest)
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / "intervals.json").write_text(
        json.dumps(
            {
                "coverage": COVERAGE,
                "calibration_years": [int(latest["year"].min()), int(latest["year"].max())],
                "quantiles": {k: list(v) for k, v in quantiles.items()},
                "volatility_floor": VOLATILITY_FLOOR,
            },
            indent=2,
        )
    )
    return summary

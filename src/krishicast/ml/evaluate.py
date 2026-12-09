"""Honest evaluation: every prediction is made by a model that never saw that year.

Two schemes, both described in the plan:

* **Rolling-origin by year** - for each test year Y, train on all years < Y and
  predict Y. A random train/test split would let the model learn future yield
  levels (seeds and practices improve every year) and overstate accuracy.
* **Unseen districts** (``spatial=True``) - additionally split districts into 5
  groups; each group's test-year rows are predicted by a model that never saw
  that district in any year. This is the same idea as subject-wise
  cross-validation in EEG work.

Skill is reported against the trend baseline:
``skill = 1 - RMSE_model / RMSE_trend`` (0 = no better than trend, 1 = perfect).
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

N_DISTRICT_GROUPS = 5


def district_group(district_id: str, n_groups: int = N_DISTRICT_GROUPS) -> int:
    """Stable assignment of a district to one of n groups (same on every machine)."""
    digest = hashlib.md5(district_id.encode()).hexdigest()
    return int(digest, 16) % n_groups


def evaluable(table: pd.DataFrame) -> pd.DataFrame:
    """Rows a forecast can be scored on: they need a trend from earlier years."""
    return table[table["trend_pred"].notna() & table["yield_t_ha"].notna()]


def rolling_predictions(
    table: pd.DataFrame,
    make_model: Callable[[], object],
    test_years: list[int],
    spatial: bool = False,
) -> pd.DataFrame:
    table = evaluable(table)
    groups = table["district_id"].map(district_group)
    out = []
    for year in test_years:
        test_mask = table["year"] == year
        if not test_mask.any():
            continue
        folds = range(N_DISTRICT_GROUPS) if spatial else [None]
        for fold in folds:
            train_mask = table["year"] < year
            fold_test = test_mask
            if fold is not None:
                train_mask &= groups != fold
                fold_test = test_mask & (groups == fold)
            if not fold_test.any() or not train_mask.any():
                continue
            model = make_model().fit(table[train_mask])
            rows = table[fold_test]
            out.append(
                pd.DataFrame(
                    {
                        "district_id": rows["district_id"].to_numpy(),
                        "state": rows["state"].to_numpy(),
                        "crop": rows["crop"].to_numpy(),
                        "year": year,
                        "yield_t_ha": rows["yield_t_ha"].to_numpy(),
                        "trend_pred": rows["trend_pred"].to_numpy(),
                        "area_ha": rows["area_ha"].to_numpy(),
                        "yield_volatility": rows["yield_volatility"].to_numpy()
                        if "yield_volatility" in rows
                        else np.nan,
                        "pred": model.predict(rows),
                    }
                )
            )
        log.info("Evaluated %s on %d", getattr(make_model(), "name", "model"), year)
    return pd.concat(out, ignore_index=True)


def _metrics(
    y: np.ndarray, pred: np.ndarray, trend: np.ndarray, area: np.ndarray
) -> dict[str, float]:
    ok = ~(np.isnan(y) | np.isnan(pred))
    y, pred, trend, area = y[ok], pred[ok], trend[ok], np.nan_to_num(area[ok], nan=0.0)
    err = pred - y
    rmse = float(np.sqrt(np.mean(err**2)))
    rmse_trend = float(np.sqrt(np.mean((trend - y) ** 2)))
    ss_res, ss_tot = float(np.sum(err**2)), float(np.sum((y - y.mean()) ** 2))
    # Area-weighted: errors in districts that grow more of the crop count more,
    # as in official production estimates.
    w = area / area.sum() if area.sum() > 0 else np.full(len(y), 1 / max(len(y), 1))
    rmse_w = float(np.sqrt(np.sum(w * err**2)))
    rmse_trend_w = float(np.sqrt(np.sum(w * (trend - y) ** 2)))
    return {
        "n": int(ok.sum()),
        "rmse_t_ha": rmse,
        "mae_t_ha": float(np.mean(np.abs(err))),
        "mape_pct": float(np.mean(np.abs(err) / np.clip(y, 0.05, None)) * 100),
        "r2": 1 - ss_res / ss_tot if ss_tot > 0 else float("nan"),
        "skill_vs_trend": 1 - rmse / rmse_trend if rmse_trend > 0 else float("nan"),
        # Share of the trend's squared error the model removes: "how much of the
        # year-to-year variation the trend misses does the model explain".
        "var_explained": 1 - (rmse / rmse_trend) ** 2 if rmse_trend > 0 else float("nan"),
        "rmse_area_w": rmse_w,
        "skill_area_w": 1 - rmse_w / rmse_trend_w if rmse_trend_w > 0 else float("nan"),
    }


def metrics_table(predictions: pd.DataFrame) -> pd.DataFrame:
    """Metrics per model x crop, plus an 'all' row per model."""
    rows = []
    for (model, crop), g in predictions.groupby(["model", "crop"]):
        rows.append({"model": model, "crop": crop, **_metrics(*_arrays(g))})
    for model, g in predictions.groupby("model"):
        rows.append({"model": model, "crop": "all", **_metrics(*_arrays(g))})
    return pd.DataFrame(rows).sort_values(["crop", "rmse_t_ha"]).reset_index(drop=True)


def _arrays(g: pd.DataFrame):
    area = g["area_ha"] if "area_ha" in g else pd.Series(1.0, index=g.index)
    return (
        g["yield_t_ha"].to_numpy(float),
        g["pred"].to_numpy(float),
        g["trend_pred"].to_numpy(float),
        area.to_numpy(float),
    )

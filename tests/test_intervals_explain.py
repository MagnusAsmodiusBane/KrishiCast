"""Prediction ranges and explanations, on the synthetic world."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from krishicast.config import CropConfig, load_crop_config
from krishicast.ml import explain, intervals
from krishicast.ml.features import build_feature_table, fill_missing_soil
from tests import synthetic


@pytest.fixture(scope="module")
def table():
    crops = load_crop_config()
    crops = CropConfig({k: v for k, v in crops.crops.items() if k in ("rice", "wheat")}, 0.17)
    w = synthetic.make_world()
    soil = fill_missing_soil(w["soil"], w["districts"])
    return build_feature_table(w["yields"], w["weather"], w["climate"], soil, w["districts"], crops)


@pytest.fixture()
def data_dir(table, tmp_path, monkeypatch):
    from krishicast.config import get_settings

    monkeypatch.setenv("KRISHICAST_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    (tmp_path / "data" / "processed").mkdir(parents=True)
    table.to_parquet(tmp_path / "data" / "processed" / "features.parquet")
    yield tmp_path
    get_settings.cache_clear()


def _fake_preds(n_years=10, per_year=400, seed=0):
    """Predictions whose errors are known: normal, scaled by each row's volatility."""
    rng = np.random.default_rng(seed)
    rows = []
    for year in range(2010, 2010 + n_years):
        vol = rng.uniform(0.05, 0.3, per_year)
        trend = rng.uniform(1, 4, per_year)
        actual = trend * (1 + vol * rng.normal(size=per_year))
        rows.append(
            pd.DataFrame(
                {
                    "year": year,
                    "crop": rng.choice(["rice", "wheat"], per_year),
                    "trend_pred": trend,
                    "pred": trend,
                    "yield_t_ha": actual,
                    "yield_volatility": vol,
                }
            )
        )
    return pd.concat(rows, ignore_index=True)


def test_ranges_cover_about_80_percent_when_errors_are_well_behaved():
    preds = _fake_preds()
    ranged = intervals.rolling_intervals(preds, list(range(2016, 2020)))
    summary, by_year = intervals.coverage_table(ranged)
    assert 0.75 <= summary.loc["all", "coverage"] <= 0.86
    assert set(by_year.index) == {2016, 2017, 2018, 2019}


def test_volatile_districts_get_wider_ranges():
    preds = _fake_preds()
    ranged = intervals.rolling_intervals(preds, [2019])
    width = ranged["upper"] - ranged["lower"]
    calm = width[ranged["yield_volatility"] < 0.1].mean()
    wild = width[ranged["yield_volatility"] > 0.25].mean()
    assert wild > 2 * calm


def test_ranges_use_only_earlier_years():
    preds = _fake_preds()
    target = preds["year"] == 2019
    shifted = preds.copy()
    shifted.loc[target, "yield_t_ha"] *= 5  # a wild target year must not change its own range
    a = intervals.rolling_intervals(preds, [2019])
    b = intervals.rolling_intervals(shifted, [2019])
    np.testing.assert_allclose(a["lower"], b["lower"])
    np.testing.assert_allclose(a["upper"], b["upper"])


def test_lower_bound_never_negative():
    preds = _fake_preds()
    preds["yield_volatility"] = 2.0
    ranged = intervals.rolling_intervals(preds, [2019])
    assert (ranged["lower"] >= 0).all()


def test_describe_gives_readable_drivers():
    assert explain.describe("flowering_precip_mm_pct", -31.4) == (
        "Rain at flowering",
        "31% below normal",
    )
    assert explain.describe("grain_fill_hot_days_anom", 4) == (
        "Hot days during grain fill",
        "4 more than normal",
    )
    assert explain.describe("yield_lag1", 2.0)[0] == "Recent yield history"
    assert explain.describe("clay_0_30", 30)[0] == "Soil"


def test_intervals_and_explain_end_to_end(data_dir):
    from krishicast.ml import train
    from krishicast.ml.models import SavedLightGBM

    models, reports = data_dir / "models", data_dir / "reports"
    train.run(n_test_years=3, models_dir=models, reports_dir=reports, model_names=["lightgbm"])
    summary = intervals.run(n_test_years=3, models_dir=models, reports_dir=reports)
    assert 0.6 <= summary.loc["all", "coverage"] <= 0.95
    q = json.loads((models / "intervals.json").read_text())["quantiles"]
    assert q["all"][0] < 0 < q["all"][1]

    # Contributions add up exactly: trend + sum = forecast.
    model = SavedLightGBM.load(models)
    table = pd.read_parquet(data_dir / "data" / "processed" / "features.parquet")
    from krishicast.ml.evaluate import evaluable

    rows = evaluable(table).tail(50)
    contrib = model.contributions(rows)
    np.testing.assert_allclose(
        rows["trend_pred"].clip(lower=0.05) + contrib.sum(axis=1), model.predict(rows), rtol=1e-6
    )

    # The hidden effects in the synthetic world are the top drivers.
    explain.run(models_dir=models, reports_dir=reports)
    drivers_md = (reports / "drivers.md").read_text()
    assert "Hot days" in drivers_md or "Daytime temperature" in drivers_md
    assert "Rain" in drivers_md
    one = rows.iloc[-1]
    text = explain.run(
        district=one["district_id"], crop=one["crop"], models_dir=models, reports_dir=reports
    )
    assert "Forecast:" in text and "80% range" in text and "Why:" in text


def test_summary_lets_opposite_effects_in_one_group_cancel():
    contrib = pd.DataFrame(
        {
            "yield_lag1": [0.8, -0.6],
            "trend_pred": [-0.7, 0.5],
            "flowering_precip_mm_pct": [-0.2, 0.1],
            "base": [0.0, 0.0],
        }
    )
    out = explain.summary(contrib, pd.DataFrame())
    assert out.loc["Recent yield history", "mean_abs_impact_t_ha"] == pytest.approx(0.1)
    assert out.loc["Rain at flowering", "mean_abs_impact_t_ha"] == pytest.approx(0.15)


def test_drivers_add_up_to_forecast_minus_trend():
    contrib = pd.Series(
        {
            "base": 0.1,
            "crop": 0.05,
            "yield_lag1": -0.4,
            "trend_pred": 0.1,
            "flowering_precip_mm_pct": -0.2,
            "grain_fill_hot_days_anom": -0.03,
            "clay_0_30": 0.01,
            "lat": 0.02,
        }
    )
    row = pd.Series(
        {
            "yield_lag1": 1.8,
            "yield_mean5": 2.0,
            "flowering_precip_mm": 0.0,
            "flowering_precip_mm_pct": -100.0,
            "grain_fill_hot_days_anom": 3.0,
        }
    )
    table = explain.drivers(contrib, row, top=3)
    assert table["impact_t_ha"].sum() == pytest.approx(contrib.sum())
    assert table.iloc[-1]["driver"] == explain.OTHER
    hist = table.set_index("driver").loc["Recent yield history"]
    assert hist["impact_t_ha"] == pytest.approx(-0.3) and "last year 1.80" in hist["detail"]
    assert "0 mm" in table.set_index("driver").loc["Rain at flowering", "detail"]


def test_history_detail_names_the_latest_published_year():
    row = pd.Series({"year": 2026, "history_lag": 4, "yield_lag1": 2.5, "yield_mean5": 2.4})
    assert explain._history_detail(row) == "2022 2.50, 5-yr avg 2.40 t/ha"
    assert explain._history_detail(row.drop("history_lag")).startswith("last year 2.50")


def test_grouped_drivers_merge_stages_and_still_add_up():
    contrib = pd.Series(
        {
            "base": 0.1,
            "crop": 0.02,
            "sowing_precip_mm_pct": 0.05,
            "flowering_precip_mm_pct": -0.30,
            "season_precip_mm_pct": 0.04,
            "grain_fill_hot_days_anom": -0.10,
            "flowering_hot_days_anom": -0.02,
            "yield_lag1": 0.2,
            "clay_pct": 0.01,
        }
    )
    row = pd.Series(
        {
            "flowering_precip_mm": 50.0,
            "flowering_precip_mm_pct": -50.0,
            "grain_fill_hot_days_anom": 4.0,
            "yield_lag1": 2.0,
            "yield_mean5": 1.9,
            "year": 2020,
        }
    )
    table = explain.grouped_drivers(contrib, row, top=4).set_index("driver")
    assert table["impact_t_ha"].sum() == pytest.approx(contrib.sum())
    assert table.loc["Rain", "impact_t_ha"] == pytest.approx(-0.21)
    assert table.loc["Rain", "detail"] == "mostly at flowering: 50 mm vs normal 100 mm (-50%)"
    assert table.loc["Heat stress", "detail"].startswith("mostly during grain fill: 4 more")
    assert explain.OTHER in table.index

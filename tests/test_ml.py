"""Tests for the feature table, the models and the evaluation scheme."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from krishicast.config import CropConfig, load_crop_config
from krishicast.ml import evaluate as ev
from krishicast.ml.features import (
    build_feature_table,
    climate_features,
    fill_missing_soil,
    history_features,
    season_year,
    stage_weather_features,
)
from krishicast.ml.models import LightGBMModel, Trend, feature_columns
from tests import synthetic


@pytest.fixture(scope="module")
def two_crops() -> CropConfig:
    crops = load_crop_config()
    return CropConfig({k: v for k, v in crops.crops.items() if k in ("rice", "wheat")}, 0.17)


@pytest.fixture(scope="module")
def world():
    return synthetic.make_world()


@pytest.fixture(scope="module")
def table(world, two_crops):
    soil = fill_missing_soil(world["soil"], world["districts"])
    return build_feature_table(
        world["yields"], world["weather"], world["climate"], soil, world["districts"], two_crops
    )


# --- season windows -------------------------------------------------------------


def test_rabi_months_after_new_year_belong_to_the_sowing_year():
    wheat = load_crop_config().crops["wheat"]
    dates = pd.Series(pd.to_datetime(["2020-11-15", "2021-02-10", "2021-03-31", "2021-11-01"]))
    assert list(season_year(dates, wheat)) == [2020, 2020, 2020, 2021]


def _daily(values: dict, start: str, end: str, district: str = "x--y") -> pd.DataFrame:
    dates = pd.date_range(start, end)
    df = pd.DataFrame({"district_id": district, "date": dates})
    for col in ("tmax", "tmin", "precip", "radiation", "rh", "soil_wetness"):
        df[col] = values.get(col, 0.0)
    return df


def test_stage_features_dry_spell_heat_and_rain():
    rice = load_crop_config().crops["rice"]
    w = _daily({"tmax": 30.0, "tmin": 20.0, "precip": 5.0}, "2020-06-01", "2020-10-31")
    september = w["date"].dt.month == 9
    w.loc[september & (w["date"].dt.day <= 12), "precip"] = 0.0  # 12-day dry spell
    w.loc[september & (w["date"].dt.day > 25), "tmax"] = 37.0  # 5 hot days at flowering
    f = stage_weather_features(w, rice).iloc[0]
    assert f["year"] == 2020
    assert f["flowering_dry_spell_max"] == 12
    assert f["flowering_hot_days"] == 5
    assert f["grain_fill_precip_mm"] == pytest.approx(31 * 5.0)
    assert f["season_gdd"] > 0


def test_incomplete_seasons_are_dropped():
    rice = load_crop_config().crops["rice"]
    # Data stops in mid-August: this season can't be described yet.
    w = _daily({"tmax": 30.0, "tmin": 20.0}, "2020-06-01", "2020-08-15")
    assert stage_weather_features(w, rice).empty


def test_climate_windows_need_every_month():
    climate = pd.DataFrame(
        {
            "index_name": "nino34",
            "year": 2020,
            "month": [6, 7, 8, 9, 4],
            "value": [1.0, 1.2, 1.4, 1.6, 0.2],
        }
    )
    out = climate_features(climate, range(2020, 2021)).iloc[0]
    assert out["nino34_jjas"] == pytest.approx(1.3)
    assert np.isnan(out["nino34_amj"])  # May is missing, and April-June needs all three


# --- leakage --------------------------------------------------------------------


def test_history_uses_only_earlier_years():
    years = np.arange(2000, 2012)
    y = pd.DataFrame(
        {
            "district_id": "a",
            "crop": "rice",
            "year": years,
            "yield_t_ha": 1.0 + 0.1 * (years - 2000),
            "area_ha": 1000.0,
        }
    )
    before = history_features(y).set_index("year")
    y.loc[y["year"] == 2011, "yield_t_ha"] = 99.0  # change the last year only
    after = history_features(y).set_index("year")
    pd.testing.assert_frame_equal(before.loc[:2011], after.loc[:2011])
    # Exact linear series: the trend from 2000-2009 predicts 2010 exactly.
    assert before.loc[2010, "trend_pred"] == pytest.approx(2.0)
    assert before.loc[2010, "yield_lag1"] == pytest.approx(1.9)
    assert np.isnan(before.loc[2003, "trend_pred"])  # fewer than 5 earlier years


def test_history_lag_hides_yields_not_yet_published():
    years = np.arange(2000, 2016)
    y = pd.DataFrame(
        {
            "district_id": "a",
            "crop": "rice",
            "year": years,
            "yield_t_ha": 1.0 + 0.1 * (years - 2000),
            "area_ha": 1000.0 + years,
        }
    )
    h = history_features(y, lag=3).set_index("year")
    # 2015 may only use yields up to 2012.
    assert h.loc[2015, "yield_lag1"] == pytest.approx(2.2)
    assert h.loc[2015, "yield_mean5"] == pytest.approx(np.mean([1.8, 1.9, 2.0, 2.1, 2.2]))
    assert h.loc[2015, "trend_pred"] == pytest.approx(2.5)  # line extended 3 years
    assert h.loc[2015, "area_lag1_log"] == pytest.approx(np.log1p(1000.0 + 2012))
    # Changing 2013 and 2014 changes nothing for 2015.
    y2 = y.copy()
    y2.loc[y2["year"].isin([2013, 2014]), "yield_t_ha"] = 99.0
    pd.testing.assert_series_equal(
        h.loc[2015], history_features(y2, lag=3).set_index("year").loc[2015]
    )
    with pytest.raises(ValueError):
        history_features(y, lag=0)


def test_auto_history_lag_follows_the_stalest_crop():
    from krishicast.ml.features import auto_history_lag

    y = pd.DataFrame({"crop": ["rice", "rice", "wheat"], "year": [2022, 2023, 2022]})
    assert auto_history_lag(y, pd.Timestamp("2026-12-09")) == 4
    assert auto_history_lag(y, pd.Timestamp("2023-01-01")) == 1


def test_current_year_area_and_production_are_never_features(table):
    cols = feature_columns(table)
    for leaky in ("area_ha", "production_t", "yield_t_ha", "yield_anomaly", "quality_flag"):
        assert leaky in table.columns  # present in the table...
        assert leaky not in cols  # ...but never a model input
    assert "trend_pred" in cols and "flowering_hot_days" in cols and "nino34_jjas" in cols


def test_rolling_evaluation_never_trains_on_the_test_year_or_later(table):
    seen = []

    class Spy(Trend):
        def fit(self, train):
            seen.append(int(train["year"].max()))
            return self

    ev.rolling_predictions(table, Spy, test_years=[2018, 2019, 2020])
    assert seen == [2017, 2018, 2019]


def test_spatial_evaluation_hides_test_districts(table):
    hidden = []

    class Spy(Trend):
        def fit(self, train):
            hidden.append(set(train["district_id"]))
            return self

        def predict(self, rows):
            assert not set(rows["district_id"]) & hidden[-1]
            return super().predict(rows)

    preds = ev.rolling_predictions(table, Spy, test_years=[2020], spatial=True)
    assert set(preds["district_id"]) == set(
        ev.evaluable(table)[lambda t: t.year == 2020].district_id
    )


# --- does it learn? ---------------------------------------------------------------


def test_lightgbm_finds_the_hidden_weather_effects(table):
    preds = pd.concat(
        [
            ev.rolling_predictions(table, m, test_years=list(range(2016, 2023))).assign(
                model=m.name if hasattr(m, "name") else m().name
            )
            for m in (Trend, LightGBMModel)
        ]
    )
    metrics = ev.metrics_table(preds).set_index(["model", "crop"])
    assert metrics.loc[("lightgbm", "all"), "skill_vs_trend"] > 0.25
    for crop in ("rice", "wheat"):
        assert (
            metrics.loc[("lightgbm", crop), "rmse_t_ha"] < metrics.loc[("trend", crop), "rmse_t_ha"]
        )


def test_lightgbm_handles_unseen_states(table):
    train = ev.evaluable(table)
    model = LightGBMModel(params={**LightGBMModel().params, "n_estimators": 50}).fit(
        train[train["state"] != "GAMMA"]
    )
    pred = model.predict(train[train["state"] == "GAMMA"])
    assert np.isfinite(pred).all()


def test_missing_soil_is_filled_from_neighbours(world):
    filled = fill_missing_soil(world["soil"], world["districts"])
    assert not filled.drop(columns="district_id").isna().any().any()


def test_train_run_writes_reports_and_model(table, tmp_path, monkeypatch):
    from krishicast.config import get_settings
    from krishicast.ml import train

    monkeypatch.setenv("KRISHICAST_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    (tmp_path / "data" / "processed").mkdir(parents=True)
    table.to_parquet(tmp_path / "data" / "processed" / "features.parquet")
    metrics = train.run(
        n_test_years=3, reports_dir=tmp_path / "reports", models_dir=tmp_path / "models"
    )
    assert {"last_year", "trend", "lightgbm"} == set(metrics["model"])
    assert (tmp_path / "reports" / "metrics.md").read_text().startswith("## Future years")
    meta = json.loads((tmp_path / "models" / "lightgbm.json").read_text())
    assert "area_ha" not in meta["features"] and meta["evaluation"]["test_years"]
    assert (tmp_path / "models" / "lightgbm.txt").stat().st_size > 1000
    get_settings.cache_clear()


def test_weather_anomalies_compare_with_the_districts_own_normal():
    from krishicast.ml.features import add_weather_anomalies

    stage = pd.DataFrame(
        {
            "district_id": ["wet"] * 3 + ["dry"] * 3,
            "year": [2000, 2001, 2020] * 2,
            "season_precip_mm": [2000.0, 2000.0, 1500.0, 400.0, 400.0, 600.0],
            "season_tmax_mean": [30.0, 30.0, 31.5, 35.0, 35.0, 34.0],
        }
    )
    out = add_weather_anomalies(stage, baseline_years=(2000, 2010)).set_index(
        ["district_id", "year"]
    )
    # 1500 mm is a 25 % deficit in the wet district; 600 mm is a 50 % surplus in the dry one.
    assert out.loc[("wet", 2020), "season_precip_mm_pct"] == pytest.approx(-25.0)
    assert out.loc[("dry", 2020), "season_precip_mm_pct"] == pytest.approx(50.0)
    assert out.loc[("wet", 2020), "season_tmax_mean_anom"] == pytest.approx(1.5)
    # 2020 is outside the baseline years, so it did not shift the normal.
    assert out.loc[("dry", 2000), "season_precip_mm_pct"] == pytest.approx(0.0)


def test_feature_sets_select_the_right_groups(table):
    from krishicast.ml.models import FeatureSet

    anomalies_only = feature_columns(
        table, FeatureSet(raw_weather=False, climate=False, state=False)
    )
    assert "flowering_hot_days_anom" in anomalies_only
    assert "season_precip_mm_pct" in anomalies_only
    assert "flowering_hot_days" not in anomalies_only
    assert not any(c.startswith("nino34") for c in anomalies_only)
    assert "state" not in anomalies_only and "crop" in anomalies_only


def test_area_weighted_metrics_favour_big_districts():
    preds = pd.DataFrame(
        {
            "model": "m",
            "crop": "rice",
            "yield_t_ha": [2.0, 2.0],
            "pred": [2.0, 3.0],  # perfect on the big district, 1 t/ha off on the small one
            "trend_pred": [2.5, 2.5],
            "area_ha": [99_000.0, 1_000.0],
        }
    )
    m = ev.metrics_table(preds).iloc[0]
    assert m["rmse_area_w"] == pytest.approx(0.1)  # sqrt(0.01 * 1)
    assert m["skill_area_w"] > m["skill_vs_trend"]


def test_experiments_produce_a_comparison_table(table):
    from krishicast.ml import experiments as exp

    fast = {"n_estimators": 60}
    chosen = [
        exp.ROUND_1[0],
        exp.Experiment(
            "A_raw", "raw", exp._lgbm(exp.FeatureSet(weather_anomalies=False), False, **fast)
        ),
        exp.Experiment("C_weighted", "anomalies, weighted", exp._lgbm(exp.ANOMALIES, True, **fast)),
    ]
    metrics = exp.run_experiments(table, [2020, 2021, 2022], chosen)
    result = exp.summary(metrics, chosen)
    assert list(result.index) == ["trend", "A_raw", "C_weighted"]
    assert result.loc["trend", "skill"] == pytest.approx(0.0)
    assert {"skill_rice", "skill_wheat", "skill_area_w"} <= set(result.columns)
    assert exp.to_markdown(result, [2020, 2021, 2022]).startswith("## Experiments")


def test_per_crop_model_trains_one_model_per_crop(table):
    from krishicast.ml.models import PerCropModel

    train = ev.evaluable(table)
    template = LightGBMModel(params={**LightGBMModel().params, "n_estimators": 40})
    model = PerCropModel(template=template).fit(train[train["year"] < 2020])
    assert set(model.models_) == {"rice", "wheat"}
    assert model.models_["rice"] is not model.models_["wheat"]
    rows = train[train["year"] == 2020]
    assert np.isfinite(model.predict(rows)).all()


def test_default_model_uses_the_chosen_setup(table):
    from krishicast.ml.models import MODELS, default_model

    model = default_model()
    assert model.area_weighted and model.params["num_leaves"] == 63
    cols = feature_columns(table, model.features)
    assert "state" not in cols and not any(c.startswith(("nino34", "dmi")) for c in cols)
    assert "season_precip_mm_pct" in cols and "season_precip_mm" not in cols
    assert MODELS["lightgbm"] is default_model

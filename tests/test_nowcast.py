"""In-season nowcast on the synthetic world."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from krishicast.config import CropConfig, load_crop_config
from krishicast.ml import nowcast as nc
from krishicast.ml.evaluate import evaluable
from krishicast.ml.features import build_feature_table, fill_missing_soil
from krishicast.ml.models import default_model
from tests import synthetic


@pytest.fixture(scope="module")
def crops() -> CropConfig:
    full = load_crop_config()
    return CropConfig({k: v for k, v in full.crops.items() if k in ("rice", "wheat")}, 0.17)


@pytest.fixture(scope="module")
def world():
    return synthetic.make_world()


@pytest.fixture(scope="module")
def table(world, crops):
    soil = fill_missing_soil(world["soil"], world["districts"])
    return build_feature_table(
        world["yields"], world["weather"], world["climate"], soil, world["districts"], crops
    )


@pytest.fixture(scope="module")
def nowcaster(world, crops):
    return nc.Nowcaster(world["weather"], world["climate"], crops)


def test_season_calendar_wraps_the_new_year(crops):
    wheat = crops.crops["wheat"]
    months = nc.season_months(wheat)
    assert months[0] == wheat.sowing_month and months.index(1) > months.index(12)
    start, end = nc.season_bounds(wheat, 2020)
    assert start == pd.Timestamp(2020, wheat.sowing_month, 1) and end.year == 2021
    assert nc.as_of_for(wheat, 2020, 0.0) == start - pd.Timedelta(days=1)
    assert nc.as_of_for(wheat, 2020, 1.0) == end
    assert nc.season_fraction(wheat, 2020, end) == 1.0


def test_shift_years_handles_29_february():
    dates = pd.Series(pd.to_datetime(["2020-02-28", "2020-02-29", "2020-03-01"]))
    shifted = nc.shift_years(dates, 1)
    assert shifted.iloc[0] == pd.Timestamp("2021-02-28") and pd.isna(shifted.iloc[1])


def test_analogs_are_the_closest_el_nino_years():
    months = pd.period_range("2000-01", "2020-12", freq="M")
    # Every year has a constant Niño value equal to (year - 2000) / 10.
    nino = pd.Series([(p.year - 2000) / 10 for p in months], index=months)
    analogs, state = nc.choose_analogs(
        nino, list(range(2000, 2015)), 2015, pd.Timestamp("2015-08-31"), k=3
    )
    assert state == pytest.approx(1.5)
    assert analogs == [2014, 2013, 2012]


def test_scenarios_keep_observed_weather_and_borrow_the_rest(nowcaster, crops):
    rice = crops.crops["rice"]
    did = nowcaster.names[0]
    as_of = nc.as_of_for(rice, 2015, 0.5)
    daily, names = nowcaster.scenario_weather("rice", [did], 2015, as_of, [2005, 2010])
    daily = daily.assign(name=names[daily["dcode"]])
    w = nowcaster.weather[nowcaster.weather["district_id"] == did].set_index("date")
    for a in (2005, 2010):
        s = daily[daily["name"] == f"{did}@{a}"].set_index("date")
        before, after = s[s.index <= as_of], s[s.index > as_of]
        np.testing.assert_allclose(before["precip"], w.loc[before.index, "precip"])
        src = nc.shift_years(after.index.to_series(), a - 2015)
        np.testing.assert_allclose(after["precip"], w.loc[src.to_numpy(), "precip"])


def test_full_season_nowcast_equals_the_normal_forecast(table, nowcaster, crops):
    year = 2019
    ev = evaluable(table)
    model = default_model().fit(ev[ev["year"] < year])
    for crop in ("rice", "wheat"):
        base = ev[(ev["year"] == year) & (ev["crop"] == crop)]
        as_of = nc.as_of_for(crops.crops[crop], year, 1.0)
        rows, _, _ = nowcaster.scenario_rows(base, crop, year, as_of, max_analog_year=year - 1)
        got = nc.summarise_scenarios(rows, model.predict(rows)).set_index("district_id")
        want = pd.Series(model.predict(base), index=base["district_id"])
        np.testing.assert_allclose(got.loc[want.index, "nowcast"], want, rtol=1e-9)


def test_analogs_never_come_from_the_target_year_or_later(table, nowcaster, crops):
    ev = evaluable(table)
    base = ev[(ev["year"] == 2010) & (ev["crop"] == "rice")]
    as_of = nc.as_of_for(crops.crops["rice"], 2010, 0.25)
    for method in ("enso", "all"):
        rows, analogs, _ = nowcaster.scenario_rows(
            base, "rice", 2010, as_of, max_analog_year=2009, method=method
        )
        assert analogs and max(analogs) <= 2009 and set(rows["analog"]) <= set(analogs)


def test_accuracy_improves_as_the_season_is_observed(table, nowcaster):
    bt = nc.backtest(table, nowcaster, default_model, [2018, 2019, 2020, 2021])
    skill = nc.skill_by_fraction(bt)
    s = skill[skill["crop"] == "all"].set_index("fraction")["rmse_t_ha"]
    assert s.loc[1.0] < s.loc[0.5] < s.loc[0.0]


def test_backtest_and_live_end_to_end(world, crops, tmp_path, monkeypatch):
    from krishicast.config import get_settings
    from krishicast.ml import train

    monkeypatch.setenv("KRISHICAST_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    processed = tmp_path / "data" / "processed"
    processed.mkdir(parents=True)
    world["yields"].to_parquet(processed / "crop_yield.parquet")
    world["weather"].to_parquet(processed / "weather_daily.parquet")
    world["climate"].to_parquet(processed / "climate_index.parquet")
    world["soil"].to_parquet(processed / "soil.parquet")
    world["districts"].to_parquet(processed / "districts.parquet")
    # A 2-year publication lag, carried from features to the saved model to live rows.
    soil = fill_missing_soil(world["soil"], world["districts"])
    lagged = build_feature_table(
        world["yields"],
        world["weather"],
        world["climate"],
        soil,
        world["districts"],
        crops,
        history_lag=2,
    )
    lagged.to_parquet(processed / "features.parquet")
    import krishicast.config as cfg

    monkeypatch.setattr(cfg, "load_crop_config", lambda: crops)
    models, reports = tmp_path / "models", tmp_path / "reports"
    try:
        train.run(n_test_years=2, model_names=["lightgbm"], models_dir=models, reports_dir=reports)
        assert json.loads((models / "lightgbm.json").read_text())["history_lag"] == 2
        summary = nc.run_backtest(n_test_years=2, models_dir=models, reports_dir=reports)
        assert set(summary["fraction"]) == set(nc.FRACTIONS)
        assert "season observed" in (reports / "nowcast.md").read_text()
        q = json.loads((models / "nowcast.json").read_text())["quantiles"]
        assert set(q["all"]) == {f"{f:.2f}" for f in nc.FRACTIONS}

        # --reuse rewrites the reports from the saved backtest without re-running it.
        (reports / "nowcast.md").unlink()
        again = nc.run_backtest(n_test_years=2, reuse=True, models_dir=models, reports_dir=reports)
        pd.testing.assert_frame_equal(summary, again)
        assert (reports / "nowcast.md").exists()

        # Live: the 2024 rice season has weather to 30 June and no yields yet.
        for method in nc.METHODS:
            res = nc.run_live(
                "rice", as_of="2024-06-30", method=method, models_dir=models, reports_dir=reports
            )
            assert len(res) > 10 and (res["year"] == 2024).all()
            assert res["nowcast"].notna().all() and (res["lower"] <= res["nowcast"]).all()
            assert (res["method"] == method).all() and (res["history_lag"] == 2).all()
        assert (reports / "nowcast_rice_2024.csv").exists()
    finally:
        get_settings.cache_clear()


def test_live_rows_work_when_official_yields_lag_years_behind(world, crops):
    """Yields are published 2-3 years late: a 2024 nowcast with yields only to 2020."""
    y = world["yields"][world["yields"]["year"] <= 2020]
    soil = fill_missing_soil(world["soil"], world["districts"])
    table = build_feature_table(
        y, world["weather"], world["climate"], soil, world["districts"], crops
    )
    n = y[y["crop"] == "rice"]["district_id"].nunique()
    # Model trained with a 1-year lag: last year's yield (2023) is simply missing.
    base = nc.live_base_rows(table, y, "rice", 2024, lag=1)
    assert len(base) == n and base["trend_pred"].notna().all()
    assert base["yield_lag1"].isna().all() and (base["year"] == 2024).all()
    # Model trained with the real 4-year lag: the latest yield (2020) is used.
    base4 = nc.live_base_rows(table, y, "rice", 2024, lag=4)
    latest = y[(y["crop"] == "rice") & (y["year"] == 2020)].set_index("district_id")["yield_t_ha"]
    got = base4.set_index("district_id")["yield_lag1"]
    np.testing.assert_allclose(got.loc[latest.index], latest)
    assert (base4["history_lag"] == 4).all()


def test_incomplete_season_gives_a_clear_error(table, nowcaster, crops):
    ev = evaluable(table)
    base = ev[(ev["year"] == 2010) & (ev["crop"] == "rice")]
    with pytest.raises(ValueError, match="weather is missing"):
        # 2026 is far past the synthetic weather (ends mid-2024)
        nowcaster.scenario_rows(base.assign(year=2026), "rice", 2026, pd.Timestamp("2026-08-31"))

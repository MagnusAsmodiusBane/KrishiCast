import pandas as pd
import pytest

from krishicast.data.crosswalk import match_districts
from krishicast.data.validate import validate_yields
from krishicast.data.yields import aggregate_and_flag, clean_apy, parse_year, read_apy_file


@pytest.mark.parametrize(
    "value, expected",
    [("1997-98", 1997), ("2019 - 2020", 2019), (2005, 2005), (2005.0, 2005), ("n/a", None)],
)
def test_parse_year(value, expected):
    assert parse_year(value) == expected


def test_reads_both_export_formats(fixtures):
    old = read_apy_file(fixtures / "apy_old_format.csv")
    new = read_apy_file(fixtures / "apy_new_format.csv")
    for df in (old, new):
        assert {"state", "district", "year", "season", "crop", "area", "production"} <= set(df)
    assert "production_units" in new and "production_units" not in old


def test_missing_columns_give_a_helpful_error(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("foo,bar\n1,2\n")
    with pytest.raises(ValueError, match="missing columns"):
        read_apy_file(bad)


def _clean(fixtures, crops):
    raw = pd.concat(
        [read_apy_file(fixtures / f) for f in ("apy_old_format.csv", "apy_new_format.csv")],
        ignore_index=True,
    )
    return clean_apy(raw, crops)


def test_clean_filters_crops_seasons_and_converts_bales(fixtures, crops):
    clean, rejected = _clean(fixtures, crops)
    assert "sugarcane" not in set(clean["crop"])  # not in config
    # Rabi rice is not in rice's configured seasons, so it is out of scope.
    assert not ((clean["crop"] == "rice") & (clean["season"] == "Rabi")).any()
    # Old file: cotton with no unit column is treated as bales (20000 * 0.17 t).
    cotton_old = clean[(clean["crop"] == "cotton") & (clean["year"] == 2005)]
    assert cotton_old["production_t"].iloc[0] == pytest.approx(3400)
    # New file: explicit Bales unit.
    cotton_new = clean[(clean["crop"] == "cotton") & (clean["year"] == 2019)]
    assert cotton_new["production_t"].iloc[0] == pytest.approx(680)
    assert (rejected["reason"] == "missing or zero area").sum() == 1


def test_crosswalk_matches_spelling_and_successor_states(fixtures, crops, districts):
    clean, _ = _clean(fixtures, crops)
    mapping = match_districts(clean, districts, overrides={}).set_index(["state", "district"])
    assert mapping.loc[("Maharashtra", "AHMADNAGAR"), "district_id"] == "maharashtra--ahmednagar"
    # A 2005 "Andhra Pradesh" row for a district that is now in Telangana.
    assert mapping.loc[("Andhra Pradesh", "WARANGAL"), "district_id"] == "telangana--warangal"
    assert mapping.loc[("Andhra Pradesh", "WARANGAL"), "method"] == "successor"
    assert mapping.loc[("Atlantis", "NOWHERE"), "method"] == "unmatched"


def test_crosswalk_override_wins(fixtures, crops, districts):
    clean, _ = _clean(fixtures, crops)
    overrides = {("ATLANTIS", "NOWHERE"): "punjab--ludhiana"}
    mapping = match_districts(clean, districts, overrides=overrides).set_index(
        ["state", "district"]
    )
    assert mapping.loc[("Atlantis", "NOWHERE"), "district_id"] == "punjab--ludhiana"


def test_fuzzy_match_catches_small_typos(districts):
    source = pd.DataFrame({"state": ["Maharashtra"], "district": ["Ahmednagr"]})
    mapping = match_districts(source, districts, overrides={})
    assert mapping["district_id"].iloc[0] == "maharashtra--ahmednagar"
    assert mapping["method"].iloc[0] == "fuzzy"


def test_aggregate_flags_outliers_and_validates(fixtures, crops, districts):
    clean, _ = _clean(fixtures, crops)
    mapping = match_districts(clean, districts, overrides={})
    merged = clean.merge(mapping, on=["state", "district"]).dropna(subset=["district_id"])
    final, outliers = aggregate_and_flag(merged, crops)

    # Pune 2008 rice: 900000 t / 60000 ha = 15 t/ha -> outside rice bounds.
    assert ((outliers["district_id"] == "maharashtra--pune") & (outliers["year"] == 2008)).any()
    pune = final[(final["district_id"] == "maharashtra--pune") & (final["crop"] == "rice")]
    assert sorted(pune["year"]) == [2005, 2006, 2007]
    assert pune.loc[pune["year"] == 2005, "yield_t_ha"].iloc[0] == pytest.approx(1.5)
    validate_yields(final)


def test_seasons_are_summed_before_yield(crops):
    df = pd.DataFrame(
        {
            "district_id": ["x", "x"],
            "crop": ["rice", "rice"],
            "year": [2020, 2020],
            "area_ha": [100.0, 300.0],
            "production_t": [200.0, 1000.0],
        }
    )
    final, _ = aggregate_and_flag(df, crops)
    assert final["yield_t_ha"].iloc[0] == pytest.approx(3.0)  # 1200 / 400


def test_india_data_portal_column_names(tmp_path, crops):
    path = tmp_path / "idp.csv"
    path.write_text(
        "state_name,district_name,crop_name,season,year,area,area_unit,production,"
        "production_unit,yield\n"
        "Punjab,LUDHIANA,Wheat,Rabi,2022-23,250000,Hectare,1250000,Tonnes,5.0\n"
        "Punjab,LUDHIANA,Cotton(lint),Kharif,2022-23,1000,Hectare,4000,Bales,0.68\n"
    )
    clean, rejected = clean_apy(read_apy_file(path), crops)
    assert rejected.empty
    assert clean.set_index("crop").loc["cotton", "production_t"] == pytest.approx(680)
    assert set(clean["year"]) == {2022}


def test_real_india_data_portal_layout(tmp_path, crops):
    """Headers like 'State Name (state_name)', a 'Total' season row, and cotton
    labelled 'Tonnes' although the numbers are bales (as in the real export)."""
    path = tmp_path / "idp_real.csv"
    path.write_text(
        "Year (year),State Name (state_name),State Code (state_code),District Name (district_name),"
        "District Code (district_code),Crop Name (crop_name),Crop Code (crop_code),"
        "Crop Type (crop_type),Season (season),Area (area),Area Unit (area_unit),"
        "Production (production),Production Unit (production_unit),Yield (yield),"
        "Yield Unit (yield_unit)\n"
        '"2002-2003","Nagaland","13","Tuensang","249","Cotton(Lint)","1101.0","Fiber Crops",'
        '"Kharif",100,"Hectare",510,"Tonnes",5.1,"Tonnes/Hectare"\n'
        '"1999-2000","Odisha","21","Kendrapara","360","Rice","101.0","Cereals","Winter",137000,'
        '"Hectare",21000,"Tonnes",0.153,"Tonnes/Hectare"\n'
        '"1999-2000","Odisha","21","Kendrapara","360","Rice","101.0","Cereals","Total",166830,'
        '"Hectare",88190,"Tonnes",0.529,"Tonnes/Hectare"\n'
    )
    clean, rejected = clean_apy(read_apy_file(path), crops)
    assert rejected.empty
    assert "Total" not in set(clean["season"])  # totals would double-count seasons
    cotton = clean[clean["crop"] == "cotton"].iloc[0]
    assert cotton["production_t"] == pytest.approx(510 * 0.17)  # bales, despite the label
    assert cotton["year"] == 2002


def test_disaster_years_are_kept(crops):
    """A cyclone year at a fifth of the usual yield is real data, not an outlier."""
    years = list(range(2000, 2010))
    df = pd.DataFrame(
        {
            "district_id": ["odisha--kendrapara"] * 10,
            "crop": ["rice"] * 10,
            "year": years,
            "area_ha": [100_000.0] * 10,
            "production_t": [150_000.0] * 9 + [30_000.0],  # 1.5 t/ha, then 0.3 t/ha
        }
    )
    final, outliers = aggregate_and_flag(df, crops)
    assert 2009 in set(final["year"]) and outliers.empty


def _series(yields, area=100_000.0, crop="wheat", start=1998):
    return pd.DataFrame(
        {
            "district_id": ["mp--seoni"] * len(yields),
            "crop": [crop] * len(yields),
            "year": list(range(start, start + len(yields))),
            "area_ha": [area] * len(yields),
            "production_t": [y * area for y in yields],
        }
    )


def test_long_run_growth_is_not_an_outlier(crops):
    # Wheat rising from 1.2 to 4.3 t/ha over 22 years: recent years are > 3x the
    # whole-series start, but each is close to its neighbours.
    yields = [1.2 + 0.14 * i for i in range(23)]
    final, outliers = aggregate_and_flag(_series(yields), crops)
    assert outliers.empty and len(final) == 23


def test_isolated_spike_is_removed(crops):
    yields = [2.0] * 10
    yields[5] = 7.0  # unit error: 3.5x its neighbours, still under wheat's maximum
    final, outliers = aggregate_and_flag(_series(yields), crops)
    assert list(outliers["reason"]) == ["over 3x local median"]


def test_deep_lows_are_kept_but_flagged(crops):
    yields = [1.2] * 10
    yields[4] = 0.05  # drought crop failure, or a reporting error: can't tell
    final, outliers = aggregate_and_flag(_series(yields, crop="groundnut"), crops)
    assert outliers.empty
    flagged = final[final["quality_flag"] == "suspect_low"]
    assert list(flagged["year"]) == [2002]


def test_zero_production_and_tiny_areas_are_removed(crops):
    df = _series([2.0] * 6)
    df.loc[1, "production_t"] = 0.0
    df.loc[2, ["area_ha", "production_t"]] = [40.0, 80.0]
    _, outliers = aggregate_and_flag(df, crops)
    assert set(outliers["reason"]) == {"zero production (likely missing)", "area under 100 ha"}

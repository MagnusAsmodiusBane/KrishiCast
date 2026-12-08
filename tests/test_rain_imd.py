"""IMD gridded rainfall: reading the binary files and averaging over districts."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest
from shapely.geometry import box

from krishicast.config import get_settings
from krishicast.data import rain_imd as imd


def _cell(lon: float, lat: float) -> tuple[int, int]:
    return int(round((lat - imd.LAT0) / imd.STEP)), int(round((lon - imd.LON0) / imd.STEP))


def _write_grd(path, grid: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    grid.astype("<f4").tofile(path)


def test_read_grd_layout_and_missing_values(tmp_path):
    grid = np.full((2, imd.NLAT, imd.NLON), imd.MISSING, dtype="float32")
    i, j = _cell(77.0, 28.5)  # Delhi
    grid[0, i, j] = 12.5
    _write_grd(tmp_path / "x.grd", grid)
    out = imd.read_grd(tmp_path / "x.grd")
    assert out.shape == (2, imd.NLAT, imd.NLON)
    assert out[0, i, j] == pytest.approx(12.5)
    assert np.isnan(out[1, i, j])  # -999 -> NaN
    # The first value in the file is the south-west corner, 6.5N 66.5E.
    assert _cell(66.5, 6.5) == (0, 0)


def test_district_means_use_cells_inside_and_skip_missing():
    geometries = {
        # 1 x 1 degree: 4 x 4 = 16 cell centres inside.
        "big": box(77.0 - 0.125, 25.0 - 0.125, 78.0 - 0.125, 26.0 - 0.125),
        # Too small to hold a cell centre -> nearest cell.
        "tiny": box(80.01, 20.01, 80.05, 20.05),
    }
    ids, weights = imd.cell_weights(geometries)
    assert ids == ["big", "tiny"]
    assert weights[0].sum() == 16 and weights[1].sum() == 1

    grid = np.zeros((1, imd.NLAT, imd.NLON), dtype="float32")
    i0, j0 = _cell(77.0, 25.0)
    grid[0, i0 : i0 + 4, j0 : j0 + 4] = 10.0
    grid[0, i0, j0] = np.nan  # one cell missing: average over the other 15
    grid[0, i0 + 1, j0] = 25.0
    ti, tj = _cell(80.0, 20.0)
    grid[0, ti, tj] = 3.0
    out = imd.district_daily_means(grid, ids, weights, pd.DatetimeIndex(["2020-07-01"]))
    got = out.set_index("district_id")["precip_imd"]
    assert got["big"] == pytest.approx((10.0 * 14 + 25.0) / 15)
    assert got["tiny"] == pytest.approx(3.0)


def test_build_table_combines_yearly_and_realtime_files(tmp_path, monkeypatch):
    monkeypatch.setenv("KRISHICAST_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    i, j = _cell(77.0, 25.0)

    yearly = np.full((365, imd.NLAT, imd.NLON), imd.MISSING, dtype="float32")
    yearly[:, i, j] = np.arange(365)
    _write_grd(imd.archive_path(2023), yearly)  # 2023: published yearly file

    for day, value in (("24_06_01", 7.0), ("24_06_02", 9.0)):  # 2024: real-time days only
        daily = np.full((1, imd.NLAT, imd.NLON), imd.MISSING, dtype="float32")
        daily[0, i, j] = value
        _write_grd(imd.realtime_dir() / f"rain_ind0.25_{day}.grd", daily)

    geojson = tmp_path / "d.geojson"
    poly = box(76.9, 24.9, 77.1, 25.1)
    geojson.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"district_id": "x"},
                        "geometry": json.loads(json.dumps(poly.__geo_interface__)),
                    }
                ],
            }
        )
    )
    table = imd.build_table(geojson, 2023, 2024).set_index("date")["precip_imd"]
    assert len(table) == 365 + 2
    assert table[pd.Timestamp("2023-01-01")] == 0.0
    assert table[pd.Timestamp("2023-12-31")] == 364.0
    assert table[pd.Timestamp("2024-06-02")] == 9.0
    get_settings.cache_clear()


def test_features_prefer_imd_rain_and_fall_back_to_power():
    from krishicast.ml.features import use_imd_rainfall

    weather = pd.DataFrame(
        {
            "district_id": ["a", "a", "island"],
            "date": pd.to_datetime(["2020-07-01", "2020-07-02", "2020-07-01"]),
            "precip": np.array([1.0, 2.0, 3.0], dtype="float32"),
        }
    )
    rain = pd.DataFrame(
        {"district_id": ["a"], "date": pd.to_datetime(["2020-07-01"]), "precip_imd": [40.0]}
    )
    out = use_imd_rainfall(weather, rain)
    assert list(out["precip"]) == [40.0, 2.0, 3.0]  # IMD where present, POWER otherwise
    assert "precip_imd" not in out


class _FakeImdlib:
    """Stands in for imdlib: writes a valid yearly file, or fails like the real server."""

    class DataNotAvailableError(Exception):
        pass

    def __init__(self, behaviour: dict):
        self.behaviour = behaviour  # year -> list of outcomes, one per attempt
        self.realtime_calls = []

    def get_data(self, var, year, _end, fn_format, file_dir):
        outcome = self.behaviour[year].pop(0)
        if outcome == "ok":
            days = 366 if year % 4 == 0 else 365
            _write_grd(
                imd.archive_path(year), np.zeros((days, imd.NLAT, imd.NLON), dtype="float32")
            )
        elif outcome == "unpublished":
            raise self.DataNotAvailableError(f"{year} not published")
        elif outcome == "dropped":
            raise ConnectionError("Connection broken: IncompleteRead(2330 bytes read)")
        elif outcome == "offline":
            raise ConnectionError("Failed to resolve 'imdpune.gov.in' ([Errno 11001] getaddrinfo)")

    def get_real_data(self, var, start, end, file_dir):
        self.realtime_calls.append((start, end))


@pytest.fixture
def fake_imd(tmp_path, monkeypatch):
    import sys

    monkeypatch.setenv("KRISHICAST_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    monkeypatch.setattr(imd, "RETRY_WAIT_S", (0, 0))

    def install(behaviour):
        fake = _FakeImdlib(behaviour)
        monkeypatch.setitem(sys.modules, "imdlib", fake)
        return fake

    yield install
    get_settings.cache_clear()


def test_dropped_downloads_are_retried_and_old_years_never_use_realtime(fake_imd):
    fake = fake_imd({2012: ["dropped", "ok"], 2013: ["dropped", "dropped", "dropped"]})
    missing = imd.download(2012, 2013)
    assert imd._valid_archive(2012)  # succeeded on the second attempt
    assert missing == [2013]  # reported for a later retry...
    assert fake.realtime_calls == []  # ...not sent to the real-time files


def test_unpublished_years_use_realtime_files(fake_imd):
    from datetime import date

    year = date.today().year
    fake = fake_imd({year: ["unpublished"]})
    assert imd.download(year, year) == []
    assert fake.realtime_calls and fake.realtime_calls[0][0] == f"{year}-01-01"


def test_offline_stops_quickly_and_keeps_finished_years(fake_imd):
    fake_imd({2010: ["ok"], 2011: ["offline"], 2012: ["offline"], 2013: ["ok"]})
    with pytest.raises(imd.IMDUnreachableError, match="run `krishicast rain` again"):
        imd.download(2010, 2013)
    assert imd._valid_archive(2010)
    assert not imd._valid_archive(2013)  # stopped instead of hammering the server


def test_features_refuse_to_mix_rainfall_sources():
    from krishicast.ml.features import imd_missing_years

    dates = pd.date_range("1997-01-01", "2014-12-31")
    dates = dates[dates.year != 2012]
    rain = pd.DataFrame({"district_id": "a", "date": dates, "precip_imd": 1.0})
    assert imd_missing_years(rain, range(1997, 2016)) == [2012, 2015]
    full = pd.DataFrame(
        {"district_id": "a", "date": pd.date_range("1997-01-01", "2015-12-31"), "precip_imd": 1.0}
    )
    assert imd_missing_years(full, range(1997, 2016)) == []

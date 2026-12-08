import json
from datetime import date

import pandas as pd
import pytest

from krishicast.data.climate import parse_dmi_html, parse_nino34
from krishicast.data.validate import validate_climate, validate_weather
from krishicast.data.weather_forecast import parse_forecast
from krishicast.data.weather_power import parse_power_json


def test_power_parsing_drops_fill_values(fixtures):
    payload = json.loads((fixtures / "power_sample.json").read_text())
    df = parse_power_json(payload, "maharashtra--pune")
    assert len(df) == 2  # the all-fill day is dropped
    assert df["tmax"].iloc[0] == pytest.approx(31.2)
    assert df["date"].iloc[0] == pd.Timestamp("2023-07-01")
    assert set(df["source"]) == {"nasa_power"}
    validate_weather(df)


def test_forecast_parsing_maps_locations_in_order(fixtures):
    payloads = json.loads((fixtures / "open_meteo_sample.json").read_text())
    ids = ["maharashtra--pune", "maharashtra--ahmednagar"]
    df = parse_forecast(payloads, ids, issued_on=date(2026, 12, 6))
    assert len(df) == 4
    second = df[df["district_id"] == "maharashtra--ahmednagar"]
    assert pd.isna(second["tmax"].iloc[1])  # null in the API becomes NaN
    assert (df["issued_on"] == pd.Timestamp("2026-12-06")).all()
    validate_weather(df)


def test_forecast_rejects_mismatched_location_count(fixtures):
    payloads = json.loads((fixtures / "open_meteo_sample.json").read_text())
    with pytest.raises(ValueError):
        parse_forecast(payloads, ["only-one"], issued_on=date(2026, 12, 6))


def test_nino34_and_dmi_parsing(fixtures):
    nino = parse_nino34((fixtures / "nino34_sample.txt").read_text())
    assert list(nino["value"]) == [0.62, 1.05, 1.40]
    assert set(nino["index_name"]) == {"nino34"}

    dmi = parse_dmi_html((fixtures / "dmi_sample.html").read_text())
    assert len(dmi) == 12 + 7  # empty future months are skipped
    oct_2025 = dmi[(dmi["year"] == 2025) & (dmi["month"] == 10)]["value"].iloc[0]
    assert oct_2025 == pytest.approx(-0.97)
    validate_climate(pd.concat([nino, dmi]))


def test_soil_district_means_and_small_district_fallback():
    import numpy as np
    from shapely.geometry import box

    from krishicast.data.soil import Grid, district_means

    # 4 x 4 pixels of 1 degree from lon 70-74, lat 20-24; value = column index.
    values = np.tile(np.arange(4, dtype=float), (4, 1))
    values[0, 0] = np.nan  # no-data pixel
    grid = Grid(values, lon_min=70.0, lat_max=24.0, res_x=1.0, res_y=1.0)
    geoms = {
        "west": box(70.0, 20.0, 72.0, 24.0),  # columns 0-1, one pixel missing
        "tiny": box(73.2, 21.2, 73.4, 21.4),  # contains no pixel centre
    }
    means = district_means(geoms, [grid])
    assert means["west"] == pytest.approx((0 * 3 + 1 * 4) / 7)
    assert means["tiny"] == pytest.approx(3.0)  # nearest pixel


def test_soil_build_table_from_tiles(tmp_path, monkeypatch):
    import numpy as np
    import tifffile

    from krishicast.data import soil

    monkeypatch.setenv("KRISHICAST_DATA_DIR", str(tmp_path))
    from krishicast.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(soil, "INDIA_BBOX", (70.0, 20.0, 74.0, 24.0))
    monkeypatch.setattr(soil, "TILES_X", 1)
    monkeypatch.setattr(soil, "TILES_Y", 1)
    (tmp_path / "raw" / "soilgrids_wcs").mkdir(parents=True)
    tile = soil.tiles()[0]
    # Clay stored as g/kg: 300 at 0-5 cm, 330 at 5-15 cm, 360 at 15-30 cm (one cell is no-data).
    for depth, stored in {"0-5cm": 300, "5-15cm": 330, "15-30cm": 360}.items():
        arr = np.full((16, 16), stored, dtype="int16")
        arr[0, 0] = soil.NODATA
        tifffile.imwrite(soil._tile_path("clay", depth, tile), arr)
    geojson = tmp_path / "d.geojson"
    geojson.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"district_id": "x"},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[70, 20], [74, 20], [74, 24], [70, 24], [70, 20]]],
                        },
                    }
                ],
            }
        )
    )
    table = soil.build_table(geojson)
    # (30*5 + 33*10 + 36*15) / 30 = 34 %
    assert table.loc[0, "clay_pct"] == pytest.approx(34.0)
    assert pd.isna(table.loc[0, "sand_pct"])  # no tiles downloaded for sand
    get_settings.cache_clear()


def test_wcs_error_pages_are_detected():
    from krishicast.data.soil import _is_tiff

    assert _is_tiff(b"II*\x00rest")
    assert not _is_tiff(b"<?xml version='1.0'?><ServiceExceptionReport>")


@pytest.mark.parametrize("fixture_name", ["dmi_sample_live.html", "dmi_sample_text.html"])
def test_dmi_parsing_handles_repeated_headers_short_rows_and_bold(fixtures, fixture_name):
    dmi = parse_dmi_html((fixtures / fixture_name).read_text())
    latest = dmi[dmi["year"] == 2026]
    assert list(latest["month"]) == list(range(1, 9))  # the 2026 row stops at August
    assert latest[latest["month"] == 8]["value"].iloc[0] == pytest.approx(0.68)  # was bold
    assert dmi[(dmi["year"] == 2025) & (dmi["month"] == 10)]["value"].iloc[0] == pytest.approx(
        -0.56
    )
    validate_climate(dmi)


def test_429_waits_a_minute_but_other_errors_back_off_quickly():
    import httpx
    from tenacity import RetryCallState

    from krishicast.data.http import _wait

    def state_for(status: int, headers: dict | None = None) -> RetryCallState:
        request = httpx.Request("GET", "https://example.org")
        response = httpx.Response(status, request=request, headers=headers or {})
        exc = httpx.HTTPStatusError("x", request=request, response=response)
        state = RetryCallState(retry_object=None, fn=None, args=(), kwargs={})
        state.attempt_number = 1
        state.set_exception((type(exc), exc, None))
        return state

    assert _wait(state_for(429)) >= 60
    assert _wait(state_for(429, {"Retry-After": "30"})) == 30
    assert _wait(state_for(503)) < 10


def test_forecast_pacing_stays_under_open_meteo_limit():
    from krishicast.data.weather_forecast import BATCH_SIZE, request_weight

    # 50 locations x 16/14 days -> about 57 weighted calls per batch.
    assert request_weight(BATCH_SIZE) == pytest.approx(50 * 16 / 14)

"""Historical and recent daily weather from NASA POWER (agroclimatology community).

Why NASA POWER for history: one request returns 30 years of daily data for a
point, the service is free with no key, and it is designed for crop modelling.
Open-Meteo's free tier counts long histories as many calls (about 350 call-units
per district for 1997-2026), so 800 districts would use a whole month's quota.
Open-Meteo is used only for the 16-day forecast (see ``weather_forecast.py``).

Data latency is a few days, so "observed so far this season" comes from POWER
and the days after that from the forecast.
"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from krishicast.config import get_settings
from krishicast.data import http

log = logging.getLogger(__name__)

POWER_URL = "https://power.larc.nasa.gov/api/temporal/daily/point"

# POWER parameter -> our column name. With community=AG radiation is in MJ/m2/day,
# the same unit Open-Meteo uses for shortwave_radiation_sum.
PARAMETERS: dict[str, str] = {
    "T2M_MAX": "tmax",
    "T2M_MIN": "tmin",
    "PRECTOTCORR": "precip",
    "ALLSKY_SFC_SW_DWN": "radiation",
    "RH2M": "rh",
    "GWETROOT": "soil_wetness",
}
WEATHER_COLUMNS = ["tmax", "tmin", "precip", "radiation", "rh", "soil_wetness"]
LATENCY_DAYS = 4


def fetch_point(client, lat: float, lon: float, start: date, end: date) -> dict:
    params = {
        "parameters": ",".join(PARAMETERS),
        "community": "AG",
        "latitude": lat,
        "longitude": lon,
        "start": start.strftime("%Y%m%d"),
        "end": end.strftime("%Y%m%d"),
        "format": "JSON",
    }
    return http.get(client, POWER_URL, params=params).json()


def parse_power_json(payload: dict, district_id: str) -> pd.DataFrame:
    """Turn a POWER JSON response into one row per day."""
    params = payload["properties"]["parameter"]
    fill = payload.get("header", {}).get("fill_value", -999.0)
    frame = pd.DataFrame(
        {PARAMETERS[k]: pd.Series(v) for k, v in params.items() if k in PARAMETERS}
    )
    frame.index = pd.to_datetime(frame.index, format="%Y%m%d")
    frame = frame.mask(frame <= fill + 1e-6)  # fill values (-999) -> NaN
    frame = frame.dropna(how="all")
    for col in WEATHER_COLUMNS:
        if col not in frame:
            frame[col] = float("nan")
    frame = frame[WEATHER_COLUMNS].astype("float32")
    frame.index.name = "date"
    frame = frame.reset_index()
    frame.insert(0, "district_id", district_id)
    frame["source"] = "nasa_power"
    return frame


def _cache_path(district_id: str) -> Path:
    return get_settings().raw_dir / "power" / f"{district_id}.json"


def _download_one(client, row, start: date, end: date, force: bool) -> tuple[str, bool]:
    path = _cache_path(row.district_id)
    if path.exists() and not force:
        return row.district_id, False
    payload = fetch_point(client, row.lat, row.lon, start, end)
    path.write_text(json.dumps(payload))
    return row.district_id, True


def download_history(
    districts: pd.DataFrame,
    start: date | None = None,
    end: date | None = None,
    force: bool = False,
) -> None:
    """Download daily weather for every district; already-cached districts are skipped,
    so an interrupted run can simply be restarted."""
    settings = get_settings()
    start = start or date(settings.history_start_year, 1, 1)
    end = end or date.today() - timedelta(days=LATENCY_DAYS)
    (settings.raw_dir / "power").mkdir(parents=True, exist_ok=True)

    done = failed = 0
    with http.make_client() as client, ThreadPoolExecutor(settings.power_workers) as pool:
        futures = {
            pool.submit(_download_one, client, row, start, end, force): row.district_id
            for row in districts.itertuples()
        }
        for i, future in enumerate(as_completed(futures), 1):
            did = futures[future]
            try:
                _, fetched = future.result()
                done += int(fetched)
            except Exception as exc:  # keep going; failures are listed at the end
                failed += 1
                log.error("POWER download failed for %s: %s", did, exc)
            if i % 50 == 0:
                log.info("Weather: %d/%d districts processed", i, len(futures))
    log.info("Weather download finished: %d fetched, %d failed", done, failed)


def build_table(districts: pd.DataFrame) -> pd.DataFrame:
    frames = []
    for did in districts["district_id"]:
        path = _cache_path(did)
        if path.exists():
            frames.append(parse_power_json(json.loads(path.read_text()), did))
    if not frames:
        raise FileNotFoundError("No cached POWER files; run the weather download first.")
    return pd.concat(frames, ignore_index=True)


def run(force: bool = False) -> pd.DataFrame:
    from krishicast.data.validate import validate_weather

    settings = get_settings()
    districts = pd.read_parquet(settings.processed_dir / "districts.parquet")
    download_history(districts, force=force)
    table = build_table(districts)
    validate_weather(table)
    table.to_parquet(settings.processed_dir / "weather_daily.parquet", index=False)
    log.info("Saved %d district-days of weather", len(table))
    return table

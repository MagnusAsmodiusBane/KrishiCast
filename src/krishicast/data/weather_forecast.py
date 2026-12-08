"""16-day daily weather forecast for every district from Open-Meteo.

This is the live input. Locations are sent in batches (Open-Meteo accepts
comma-separated coordinates), so ~800 districts take about 16 requests, well
inside the free non-commercial limit. Open-Meteo data is CC BY 4.0: credit it
in the app.
"""

from __future__ import annotations

import logging
import time
from datetime import date

import pandas as pd

from krishicast.config import get_settings
from krishicast.data import http
from krishicast.data.weather_power import WEATHER_COLUMNS

log = logging.getLogger(__name__)

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
FORECAST_DAYS = 16
BATCH_SIZE = 50

# Open-Meteo weights each request: locations x (days / 14) x (variables / 10).
# The free tier allows 600 weighted calls a minute; we pace requests to use at
# most half of that, so the ~16 batches take about three minutes.
MAX_WEIGHT_PER_MINUTE = 300

# Open-Meteo daily variable -> our column name (same units as NASA POWER).
VARIABLES: dict[str, str] = {
    "temperature_2m_max": "tmax",
    "temperature_2m_min": "tmin",
    "precipitation_sum": "precip",
    "shortwave_radiation_sum": "radiation",
    "relative_humidity_2m_mean": "rh",
}


def request_weight(n_locations: int) -> float:
    return n_locations * max(1.0, FORECAST_DAYS / 14) * max(1.0, len(VARIABLES) / 10)


def fetch_batch(client, batch: pd.DataFrame) -> list[dict]:
    params = {
        "latitude": ",".join(f"{v:.4f}" for v in batch["lat"]),
        "longitude": ",".join(f"{v:.4f}" for v in batch["lon"]),
        "daily": ",".join(VARIABLES),
        "timezone": "Asia/Kolkata",
        "forecast_days": FORECAST_DAYS,
    }
    payload = http.get(client, FORECAST_URL, params=params).json()
    # One location returns an object, several return a list.
    return payload if isinstance(payload, list) else [payload]


def parse_forecast(payloads: list[dict], district_ids: list[str], issued_on: date) -> pd.DataFrame:
    if len(payloads) != len(district_ids):
        raise ValueError(f"Got {len(payloads)} locations back for {len(district_ids)} requested")
    frames = []
    for payload, did in zip(payloads, district_ids, strict=True):
        daily = payload["daily"]
        frame = pd.DataFrame({"date": pd.to_datetime(daily["time"])})
        for api_name, col in VARIABLES.items():
            frame[col] = pd.to_numeric(pd.Series(daily.get(api_name)), errors="coerce")
        frame.insert(0, "district_id", did)
        frames.append(frame)
    table = pd.concat(frames, ignore_index=True)
    for col in WEATHER_COLUMNS:
        if col not in table:
            table[col] = float("nan")
    table[WEATHER_COLUMNS] = table[WEATHER_COLUMNS].astype("float32")
    table["source"] = "open_meteo_forecast"
    table["issued_on"] = pd.Timestamp(issued_on)
    return table[["district_id", "date", *WEATHER_COLUMNS, "source", "issued_on"]]


def run() -> pd.DataFrame:
    settings = get_settings()
    districts = pd.read_parquet(settings.processed_dir / "districts.parquet")
    issued_on = date.today()
    frames = []
    with http.make_client() as client:
        for start in range(0, len(districts), BATCH_SIZE):
            batch = districts.iloc[start : start + BATCH_SIZE]
            started = time.monotonic()
            payloads = fetch_batch(client, batch)
            frames.append(parse_forecast(payloads, list(batch["district_id"]), issued_on))
            log.info("Forecast: %d/%d districts", start + len(batch), len(districts))
            if start + BATCH_SIZE < len(districts):
                pause = 60 * request_weight(len(batch)) / MAX_WEIGHT_PER_MINUTE
                time.sleep(max(0.0, pause - (time.monotonic() - started)))
    table = pd.concat(frames, ignore_index=True)
    table.to_parquet(settings.processed_dir / "weather_forecast.parquet", index=False)
    log.info("Saved %d-day forecast for %d districts", FORECAST_DAYS, len(districts))
    return table

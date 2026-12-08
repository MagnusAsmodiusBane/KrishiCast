"""Load the processed phase-1 tables that the ML code needs."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

WEATHER_COLUMNS = [
    "district_id",
    "date",
    "tmax",
    "tmin",
    "precip",
    "radiation",
    "rh",
    "soil_wetness",
]


def load_processed(processed: Path) -> dict[str, pd.DataFrame]:
    needed = {
        "yields": "crop_yield.parquet",
        "weather": "weather_daily.parquet",
        "climate": "climate_index.parquet",
        "soil": "soil.parquet",
        "districts": "districts.parquet",
    }
    missing = [f for f in needed.values() if not (processed / f).exists()]
    if missing:
        raise FileNotFoundError(f"Missing {missing} in {processed}; run the phase-1 pipeline.")
    data = {name: pd.read_parquet(processed / f) for name, f in needed.items()}
    data["weather"] = data["weather"][WEATHER_COLUMNS]
    rain = processed / "rain_imd.parquet"
    data["rain_imd"] = pd.read_parquet(rain) if rain.exists() else None
    return data

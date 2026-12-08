"""Data contracts for every processed table (Pandera).

A pipeline step validates its output before saving it, so bad data fails
loudly at the step that produced it instead of silently skewing the model.
"""

from __future__ import annotations

import pandas as pd
import pandera.pandas as pa

from krishicast.config import load_crop_config

districts_schema = pa.DataFrameSchema(
    {
        "district_id": pa.Column(str, unique=True),
        "state": pa.Column(str),
        "district": pa.Column(str),
        "name": pa.Column(str),
        "lat": pa.Column(float, pa.Check.in_range(6.0, 37.5)),
        "lon": pa.Column(float, pa.Check.in_range(68.0, 97.5)),
        "area_km2": pa.Column(float, pa.Check.gt(0)),
    },
    strict=False,
)


def _yields_schema() -> pa.DataFrameSchema:
    crops = list(load_crop_config().crops)
    return pa.DataFrameSchema(
        {
            "district_id": pa.Column(str),
            "crop": pa.Column(str, pa.Check.isin(crops)),
            "year": pa.Column(int, pa.Check.in_range(1960, 2035)),
            "area_ha": pa.Column(float, pa.Check.gt(0)),
            "production_t": pa.Column(float, pa.Check.ge(0)),
            "yield_t_ha": pa.Column(float, pa.Check.in_range(0, 15)),
        },
        unique=["district_id", "crop", "year"],
        strict=False,
        coerce=True,
    )


weather_schema = pa.DataFrameSchema(
    {
        "district_id": pa.Column(str),
        "date": pa.Column("datetime64[ns]"),
        "tmax": pa.Column(float, pa.Check.in_range(-30, 55), nullable=True),
        "tmin": pa.Column(float, pa.Check.in_range(-45, 45), nullable=True),
        "precip": pa.Column(float, pa.Check.in_range(0, 1000), nullable=True),
        "radiation": pa.Column(float, pa.Check.in_range(0, 45), nullable=True),
        "rh": pa.Column(float, pa.Check.in_range(0, 100), nullable=True),
        "soil_wetness": pa.Column(float, pa.Check.in_range(0, 1), nullable=True),
    },
    checks=[pa.Check(lambda df: (df["tmax"] >= df["tmin"] - 0.5) | df["tmax"].isna())],
    unique=["district_id", "date"],
    strict=False,
    coerce=True,
)

climate_schema = pa.DataFrameSchema(
    {
        "index_name": pa.Column(str, pa.Check.isin(["nino34", "dmi"])),
        "year": pa.Column(int, pa.Check.in_range(1850, 2100)),
        "month": pa.Column(int, pa.Check.in_range(1, 12)),
        "value": pa.Column(float, pa.Check.in_range(-6, 6)),
    },
    unique=["index_name", "year", "month"],
    coerce=True,
)


def validate_districts(df: pd.DataFrame) -> pd.DataFrame:
    return districts_schema.validate(df, lazy=True)


def validate_yields(df: pd.DataFrame) -> pd.DataFrame:
    return _yields_schema().validate(df, lazy=True)


def validate_weather(df: pd.DataFrame) -> pd.DataFrame:
    return weather_schema.validate(df, lazy=True)


def validate_climate(df: pd.DataFrame) -> pd.DataFrame:
    return climate_schema.validate(df, lazy=True)

"""Load processed parquet files into the database with idempotent upserts.

Running the loader twice gives the same database: rows are inserted or, if the
primary key exists, updated. PostgreSQL and SQLite (used in tests) are both
supported.
"""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Iterable
from pathlib import Path

import pandas as pd
from sqlalchemy import Engine, Table
from sqlalchemy.dialects import postgresql, sqlite

from krishicast.config import get_settings
from krishicast.db.models import (
    ClimateIndex,
    CropYield,
    District,
    DistrictAlias,
    Soil,
    WeatherDaily,
    WeatherForecast,
)

log = logging.getLogger(__name__)

# Bound parameters per statement: PostgreSQL allows 65,535 and SQLite 32,766.
MAX_PARAMS = 30_000


def _clean_value(v):
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    if v is pd.NA or v is pd.NaT:
        return None
    if isinstance(v, pd.Timestamp):
        return v.date()
    return v


def _copy_value(v):
    v = _clean_value(v)
    return json.dumps(v) if isinstance(v, (dict, list)) else v


def _records(df: pd.DataFrame) -> Iterable[list[dict]]:
    cols = list(df.columns)
    rows_per_chunk = max(1, MAX_PARAMS // max(1, len(cols)))
    for start in range(0, len(df), rows_per_chunk):
        chunk = df.iloc[start : start + rows_per_chunk]
        yield [
            {c: _clean_value(v) for c, v in zip(cols, row, strict=True)}
            for row in chunk.itertuples(index=False, name=None)
        ]


COPY_THRESHOLD_ROWS = 50_000


def _pg_copy_upsert(engine: Engine, table: Table, df: pd.DataFrame, conflict_cols: list[str]):
    """Fast path for big tables on PostgreSQL: COPY into a temp table, then one
    INSERT ... ON CONFLICT. About 10x faster than batched INSERTs for weather."""
    cols = list(df.columns)
    col_list = ", ".join(f'"{c}"' for c in cols)
    updates = ", ".join(f'"{c}" = EXCLUDED."{c}"' for c in cols if c not in conflict_cols)
    conflict = ", ".join(f'"{c}"' for c in conflict_cols)
    raw = engine.raw_connection()
    try:
        with raw.cursor() as cur:
            cur.execute(
                f'CREATE TEMP TABLE _stage (LIKE "{table.name}" INCLUDING DEFAULTS) ON COMMIT DROP'
            )
            with cur.copy(f"COPY _stage ({col_list}) FROM STDIN") as copy:
                for row in df.itertuples(index=False, name=None):
                    copy.write_row([_copy_value(v) for v in row])
            action = f"DO UPDATE SET {updates}" if updates else "DO NOTHING"
            cur.execute(
                f'INSERT INTO "{table.name}" ({col_list}) SELECT {col_list} FROM _stage '
                f"ON CONFLICT ({conflict}) {action}"
            )
        raw.commit()
    finally:
        raw.close()
    return len(df)


def upsert(engine: Engine, table: Table, df: pd.DataFrame, conflict_cols: list[str]) -> int:
    """Insert rows; on primary-key conflict update the non-key columns."""
    if df.empty:
        return 0
    dialect = engine.dialect.name
    if dialect == "postgresql" and len(df) >= COPY_THRESHOLD_ROWS:
        return _pg_copy_upsert(engine, table, df, conflict_cols)
    insert_fn = {"postgresql": postgresql.insert, "sqlite": sqlite.insert}.get(dialect)
    if insert_fn is None:
        raise NotImplementedError(f"Upsert not implemented for {dialect}")
    update_cols = [c for c in df.columns if c not in conflict_cols]
    total = 0
    with engine.begin() as conn:
        for batch in _records(df):
            stmt = insert_fn(table).values(batch)
            if update_cols:
                stmt = stmt.on_conflict_do_update(
                    index_elements=conflict_cols,
                    set_={c: stmt.excluded[c] for c in update_cols},
                )
            else:
                stmt = stmt.on_conflict_do_nothing(index_elements=conflict_cols)
            conn.execute(stmt)
            total += len(batch)
    return total


def load_districts(engine: Engine, processed: Path) -> int:
    df = pd.read_parquet(processed / "districts.parquet")
    geo_path = processed / "districts.geojson"
    if geo_path.exists():
        features = json.loads(geo_path.read_text())["features"]
        geoms = {f["properties"]["district_id"]: f["geometry"] for f in features}
        df["geometry"] = df["district_id"].map(geoms)
    return upsert(engine, District.__table__, df, ["district_id"])


def load_aliases(engine: Engine, interim: Path) -> int:
    path = interim / "district_matches.csv"
    if not path.exists():
        return 0
    df = pd.read_csv(path).rename(columns={"state": "source_state", "district": "source_district"})
    df = df.astype({"source_state": str, "source_district": str})
    df["district_id"] = df["district_id"].where(df["district_id"].notna(), None)
    return upsert(engine, DistrictAlias.__table__, df, ["source_state", "source_district"])


def load_table(engine: Engine, model, path: Path, keys: list[str]) -> int:
    if not path.exists():
        log.info("Skipping %s (no %s yet)", model.__tablename__, path.name)
        return 0
    df = pd.read_parquet(path)
    cols = [c.name for c in model.__table__.columns if c.name in df.columns]
    return upsert(engine, model.__table__, df[cols], keys)


def load_all(engine: Engine) -> dict[str, int]:
    settings = get_settings()
    p, i = settings.processed_dir, settings.interim_dir
    counts = {"district": load_districts(engine, p), "district_alias": load_aliases(engine, i)}
    counts["crop_yield"] = load_table(
        engine, CropYield, p / "crop_yield.parquet", ["district_id", "crop", "year"]
    )
    counts["soil"] = load_table(engine, Soil, p / "soil.parquet", ["district_id"])
    counts["climate_index"] = load_table(
        engine, ClimateIndex, p / "climate_index.parquet", ["index_name", "year", "month"]
    )
    counts["weather_daily"] = load_table(
        engine, WeatherDaily, p / "weather_daily.parquet", ["district_id", "date"]
    )
    counts["weather_forecast"] = load_table(
        engine,
        WeatherForecast,
        p / "weather_forecast.parquet",
        ["district_id", "issued_on", "date"],
    )
    for name, n in counts.items():
        log.info("Loaded %s: %d rows", name, n)
    return counts

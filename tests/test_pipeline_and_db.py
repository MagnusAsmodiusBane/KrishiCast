"""End to end on fixture data: districts -> yields -> parquet -> migrated DB -> upserts."""

import json
import os
import shutil

import pandas as pd
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from krishicast.config import PROJECT_ROOT, get_settings
from krishicast.data import districts as districts_step
from krishicast.data import yields as yields_step
from krishicast.data.climate import parse_nino34
from krishicast.data.weather_power import parse_power_json
from krishicast.db.load import load_all


def _database_urls(tmp_path):
    urls = [f"sqlite:///{tmp_path / 'test.db'}"]
    if os.environ.get("KRISHICAST_TEST_DATABASE_URL"):
        urls.append(os.environ["KRISHICAST_TEST_DATABASE_URL"])
    return urls


def _migrate(url: str, revision: str = "head") -> None:
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    if revision == "base":
        command.downgrade(cfg, "base")
    else:
        command.upgrade(cfg, revision)


def _run_pipeline(fixtures):
    settings = get_settings()
    districts_step.run()
    yields_step.run()
    # Weather and climate come from fixture payloads instead of the network.
    payload = json.loads((fixtures / "power_sample.json").read_text())
    parse_power_json(payload, "maharashtra--pune").to_parquet(
        settings.processed_dir / "weather_daily.parquet", index=False
    )
    parse_nino34((fixtures / "nino34_sample.txt").read_text()).to_parquet(
        settings.processed_dir / "climate_index.parquet", index=False
    )
    return settings


def test_pipeline_writes_reports(data_dir, fixtures):
    settings = _run_pipeline(fixtures)
    yields = pd.read_parquet(settings.processed_dir / "crop_yield.parquet")
    assert {"maharashtra--pune", "telangana--warangal", "punjab--ludhiana"} <= set(
        yields["district_id"]
    )
    unmatched = pd.read_csv(settings.interim_dir / "unmatched_districts.csv")
    assert list(unmatched["district"]) == ["NOWHERE"]
    rejected = pd.read_csv(settings.interim_dir / "yield_rejected_rows.csv")
    assert {"missing or zero area", "above crop maximum"} <= set(rejected["reason"])
    geo = json.loads((settings.processed_dir / "districts.geojson").read_text())
    assert len(geo["features"]) == 4


def test_migrate_load_and_reload_is_idempotent(data_dir, fixtures, tmp_path):
    _run_pipeline(fixtures)
    for url in _database_urls(tmp_path):
        _migrate(url)
        engine = create_engine(url)
        try:
            tables = set(inspect(engine).get_table_names())
            assert {"district", "crop_yield", "weather_daily", "climate_index"} <= tables

            first = load_all(engine)
            second = load_all(engine)  # upserts: same row counts, no duplicates
            assert first == second
            with engine.connect() as conn:
                n_yield = conn.execute(text("select count(*) from crop_yield")).scalar_one()
                n_alias = conn.execute(text("select count(*) from district_alias")).scalar_one()
                pune = conn.execute(
                    text(
                        "select yield_t_ha from crop_yield where district_id='maharashtra--pune' "
                        "and crop='rice' and year=2005"
                    )
                ).scalar_one()
            assert n_yield == first["crop_yield"]
            assert n_alias == first["district_alias"]
            assert pune == pytest.approx(1.5)
        finally:
            engine.dispose()
            if url.startswith("postgresql"):
                _migrate(url, "base")


def test_updated_values_overwrite_on_reload(data_dir, fixtures, tmp_path):
    settings = _run_pipeline(fixtures)
    url = f"sqlite:///{tmp_path / 'upd.db'}"
    _migrate(url)
    engine = create_engine(url)
    load_all(engine)

    path = settings.processed_dir / "crop_yield.parquet"
    df = pd.read_parquet(path)
    df.loc[df["district_id"] == "punjab--ludhiana", "yield_t_ha"] = 9.99
    df.to_parquet(path, index=False)
    load_all(engine)
    with engine.connect() as conn:
        values = conn.execute(
            text("select distinct yield_t_ha from crop_yield where district_id='punjab--ludhiana'")
        ).scalars()
        assert set(values) == {9.99}
    engine.dispose()
    shutil.rmtree(tmp_path, ignore_errors=True)


@pytest.mark.skipif(
    not os.environ.get("KRISHICAST_TEST_DATABASE_URL"), reason="needs a PostgreSQL test database"
)
def test_postgres_copy_path_matches_insert_path(data_dir, fixtures, monkeypatch):
    from krishicast.db import load as load_mod

    _run_pipeline(fixtures)
    url = os.environ["KRISHICAST_TEST_DATABASE_URL"]
    _migrate(url)
    engine = create_engine(url)
    try:
        expected = load_all(engine)
        monkeypatch.setattr(load_mod, "COPY_THRESHOLD_ROWS", 1)  # force COPY for every table
        assert load_all(engine) == expected
        with engine.connect() as conn:
            assert (
                conn.execute(text("select count(*) from crop_yield")).scalar_one()
                == (expected["crop_yield"])
            )
    finally:
        engine.dispose()
        _migrate(url, "base")

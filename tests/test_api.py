"""The API, against a migrated SQLite database seeded by hand, then end-to-end
with forecasts published from the synthetic world."""

from __future__ import annotations

import datetime as dt
import json

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from krishicast.api.app import create_app
from krishicast.config import PROJECT_ROOT
from krishicast.db.models import (
    CropYield,
    District,
    Forecast,
    ForecastDriver,
    ForecastRun,
    Report,
)

SQUARE = {"type": "Polygon", "coordinates": [[[73, 18], [74, 18], [74, 19], [73, 19], [73, 18]]]}


def migrated_engine(tmp_path, name="api.db"):
    url = f"sqlite:///{tmp_path / name}"
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    return create_engine(url)


def _run(run_id, as_of, observed, latest):
    return ForecastRun(
        run_id=run_id,
        crop="wheat",
        season_year=2026,
        as_of=as_of,
        season_observed=observed,
        method="all",
        analog_years=[2001, 2002],
        nino_state=1.8,
        history_lag=4,
        latest_yield_year=2022,
        coverage=0.8,
        model_version="0.1.0 test",
        created_at=dt.datetime(2026, 12, 9, tzinfo=dt.UTC),
        is_latest=latest,
    )


@pytest.fixture()
def seeded_engine(tmp_path):
    engine = migrated_engine(tmp_path)
    with Session(engine) as s, s.begin():
        s.add_all(
            [
                District(
                    district_id="maharashtra--pune",
                    state="MAHARASHTRA",
                    district="PUNE",
                    name="Pune",
                    lat=18.5,
                    lon=73.9,
                    area_km2=15643,
                    geometry=SQUARE,
                ),
                District(
                    district_id="maharashtra--nashik",
                    state="MAHARASHTRA",
                    district="NASHIK",
                    name="Nashik",
                    lat=20.0,
                    lon=73.8,
                    area_km2=15530,
                ),
                District(
                    district_id="punjab--ludhiana",
                    state="PUNJAB",
                    district="LUDHIANA",
                    name="Ludhiana",
                    lat=30.9,
                    lon=75.8,
                    area_km2=3767,
                ),
            ]
        )
        s.flush()
        for y in range(2015, 2023):
            s.add(
                CropYield(
                    district_id="punjab--ludhiana",
                    crop="wheat",
                    year=y,
                    area_ha=250000,
                    production_t=250000 * 4.5,
                    yield_t_ha=4.5,
                )
            )
        s.add(
            CropYield(
                district_id="maharashtra--pune",
                crop="rice",
                year=2020,
                area_ha=60000,
                production_t=120000,
                yield_t_ha=2.0,
            )
        )
        s.add_all(
            [_run(1, dt.date(2026, 11, 15), 0.1, False), _run(2, dt.date(2026, 12, 1), 0.21, True)]
        )
        s.flush()
        for run_id, nowcast in ((1, 4.6), (2, 4.4)):
            s.add(
                Forecast(
                    run_id=run_id,
                    district_id="punjab--ludhiana",
                    trend_t_ha=4.8,
                    nowcast_t_ha=nowcast,
                    lower_t_ha=4.0,
                    upper_t_ha=5.0,
                    scenario_p10_t_ha=4.2,
                    scenario_p90_t_ha=4.7,
                    change_vs_trend_pct=(nowcast / 4.8 - 1) * 100,
                    latest_yield_t_ha=4.5,
                    area_ha=244700.0,
                )
            )
        s.add(
            Forecast(
                run_id=2,
                district_id="maharashtra--nashik",
                trend_t_ha=2.0,
                nowcast_t_ha=2.2,
                lower_t_ha=1.5,
                upper_t_ha=2.9,
                scenario_p10_t_ha=2.0,
                scenario_p90_t_ha=2.4,
                change_vs_trend_pct=10.0,
                latest_yield_t_ha=None,
            )
        )
        s.add_all(
            [
                ForecastDriver(
                    run_id=2,
                    district_id="punjab--ludhiana",
                    rank=0,
                    driver="Rain",
                    detail="mostly at sowing",
                    impact_t_ha=-0.3,
                ),
                ForecastDriver(
                    run_id=2,
                    district_id="punjab--ludhiana",
                    rank=1,
                    driver="Recent yield history",
                    detail="",
                    impact_t_ha=-0.1,
                ),
            ]
        )
        s.add(
            Report(
                name="nowcast_skill",
                payload=[{"fraction": 0.0, "skill_vs_trend": 0.12}],
                updated_at=dt.datetime(2026, 12, 9, tzinfo=dt.UTC),
            )
        )
        s.add(
            Report(
                name="model_info",
                payload={"history_lag": 4},
                updated_at=dt.datetime(2026, 12, 9, tzinfo=dt.UTC),
            )
        )
    return engine


@pytest.fixture()
def client(seeded_engine):
    return TestClient(create_app(seeded_engine))


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "database": True}


def test_meta_and_crops(client):
    meta = client.get("/api/v1/meta").json()
    assert meta["crops_published"] == ["wheat"] and meta["latest_as_of"] == "2026-12-01"
    crops = {c["crop"]: c for c in client.get("/api/v1/crops").json()}
    assert crops["wheat"]["latest_run"]["run_id"] == 2
    assert crops["rice"]["latest_run"] is None
    months = crops["wheat"]["season_months"]
    assert months.index(1) > months.index(12)  # Nov/Dec before Jan for rabi wheat


def test_district_list_filters(client):
    ids = lambda r: [d["district_id"] for d in r.json()]  # noqa: E731
    assert len(client.get("/api/v1/districts").json()) == 3
    assert ids(client.get("/api/v1/districts", params={"state": "maharashtra"})) == [
        "maharashtra--nashik",
        "maharashtra--pune",
    ]
    assert ids(client.get("/api/v1/districts", params={"q": "ludh"})) == ["punjab--ludhiana"]
    assert ids(client.get("/api/v1/districts", params={"crop": "wheat"})) == ["punjab--ludhiana"]


def test_geojson_has_only_districts_with_shapes(client):
    geo = client.get("/api/v1/districts/geojson").json()
    assert geo["type"] == "FeatureCollection"
    assert [f["id"] for f in geo["features"]] == ["maharashtra--pune"]
    assert geo["features"][0]["geometry"] == SQUARE


def test_district_detail_and_yields(client):
    d = client.get("/api/v1/districts/punjab--ludhiana").json()
    assert d["crops"] == [{"crop": "wheat", "first_year": 2015, "last_year": 2022, "n_years": 8}]
    ys = client.get("/api/v1/districts/punjab--ludhiana/yields", params={"crop": "wheat"}).json()
    assert [y["year"] for y in ys] == list(range(2015, 2023))
    assert client.get("/api/v1/districts/nowhere--x").status_code == 404


def test_forecast_map_uses_the_latest_run(client):
    body = client.get("/api/v1/forecasts/wheat").json()
    assert body["run"]["run_id"] == 2 and body["run"]["analog_years"] == [2001, 2002]
    assert [f["district_id"] for f in body["forecasts"]] == [
        "punjab--ludhiana",  # sorted by change vs trend, biggest drop first
        "maharashtra--nashik",
    ]
    old = client.get("/api/v1/forecasts/wheat", params={"run_id": 1}).json()
    assert old["forecasts"][0]["nowcast_t_ha"] == 4.6
    areas = {f["district_id"]: f["area_ha"] for f in body["forecasts"]}
    assert areas == {"punjab--ludhiana": 244700.0, "maharashtra--nashik": None}
    assert client.get("/api/v1/forecasts/rice").status_code == 404
    assert client.get("/api/v1/forecasts/wheat", params={"run_id": 99}).status_code == 404


def test_forecast_detail(client):
    d = client.get("/api/v1/forecasts/wheat/punjab--ludhiana").json()
    assert d["nowcast_t_ha"] == 4.4 and d["district"]["name"] == "Ludhiana"
    assert [x["driver"] for x in d["drivers"]] == ["Rain", "Recent yield history"]
    assert [p["nowcast_t_ha"] for p in d["season_runs"]] == [4.6, 4.4]  # how it moved
    assert [y["year"] for y in d["recent_yields"]][-1] == 2022
    assert client.get("/api/v1/forecasts/wheat/maharashtra--pune").status_code == 404


def test_accuracy(client):
    a = client.get("/api/v1/accuracy").json()
    assert a["nowcast_skill"][0]["skill_vs_trend"] == 0.12
    assert a["model_info"] == {"history_lag": 4} and a["model_metrics"] is None


def test_read_only_cors_cache_and_docs(client):
    assert client.post("/api/v1/forecasts/wheat").status_code == 405
    r = client.get("/api/v1/meta", headers={"Origin": "http://localhost:5173"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "max-age" in r.headers["cache-control"]
    r = client.get("/api/v1/meta", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers
    assert client.get("/openapi.json").json()["info"]["title"] == "KrishiCast API"


def test_health_reports_a_broken_database(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'missing' / 'x.db'}")
    body = TestClient(create_app(engine)).get("/health").json()
    assert body == {"status": "degraded", "database": False}


# ---------------------------------------------------------------- end to end


def test_publish_then_serve(tmp_path, monkeypatch):
    """Train on the synthetic world, publish twice, read everything back via the API."""
    import krishicast.config as cfg
    from krishicast import publish
    from krishicast.config import CropConfig, get_settings, load_crop_config
    from krishicast.db.load import upsert
    from krishicast.ml import train
    from krishicast.ml.features import build_feature_table, fill_missing_soil
    from tests import synthetic

    full = load_crop_config()
    crops = CropConfig({k: v for k, v in full.crops.items() if k in ("rice", "wheat")}, 0.17)
    monkeypatch.setattr(cfg, "load_crop_config", lambda: crops)
    monkeypatch.setenv("KRISHICAST_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    try:
        world = synthetic.make_world()
        processed = tmp_path / "data" / "processed"
        processed.mkdir(parents=True)
        for key, name in (
            ("yields", "crop_yield"),
            ("weather", "weather_daily"),
            ("climate", "climate_index"),
            ("soil", "soil"),
            ("districts", "districts"),
        ):
            world[key].to_parquet(processed / f"{name}.parquet")
        soil = fill_missing_soil(world["soil"], world["districts"])
        table = build_feature_table(
            world["yields"],
            world["weather"],
            world["climate"],
            soil,
            world["districts"],
            crops,
            history_lag=2,
        )
        table.to_parquet(processed / "features.parquet")
        models, reports = tmp_path / "models", tmp_path / "reports"
        train.run(n_test_years=2, model_names=["lightgbm"], models_dir=models, reports_dir=reports)

        engine = migrated_engine(tmp_path, "e2e.db")
        upsert(engine, District.__table__, world["districts"], ["district_id"])
        yields = world["yields"].assign(
            production_t=world["yields"]["yield_t_ha"] * world["yields"]["area_ha"]
        )
        upsert(
            engine,
            CropYield.__table__,
            yields[["district_id", "crop", "year", "area_ha", "production_t", "yield_t_ha"]],
            ["district_id", "crop", "year"],
        )

        for as_of in ("2024-06-15", "2024-06-30", "2024-06-30"):  # last one: a re-run
            done = publish.run(
                crops=["rice"], as_of=as_of, engine=engine, models_dir=models, reports_dir=reports
            )
            assert done["districts"].iloc[0] > 10

        client = TestClient(create_app(engine))
        body = client.get("/api/v1/forecasts/rice").json()
        assert body["run"]["season_year"] == 2024 and body["run"]["history_lag"] == 2
        assert body["run"]["as_of"] == "2024-06-30"
        did = body["forecasts"][0]["district_id"]
        d = client.get(f"/api/v1/forecasts/rice/{did}").json()
        assert d["area_ha"] > 0  # latest published area, carried from the yields
        total = sum(x["impact_t_ha"] for x in d["drivers"])
        assert total == pytest.approx(d["nowcast_t_ha"] - d["trend_t_ha"], abs=1e-6)
        assert len(d["drivers"]) <= publish.TOP_DRIVERS + 2  # + "other" + scenario spread
        assert [p["as_of"] for p in d["season_runs"]] == ["2024-06-15", "2024-06-30"]
        assert client.get("/api/v1/accuracy").json()["model_info"]["history_lag"] == 2

        with Session(engine) as s:  # older runs keep forecasts but drop their drivers
            runs = s.scalars(select(ForecastRun).order_by(ForecastRun.run_id)).all()
            assert [r.is_latest for r in runs] == [False, True]  # the re-run replaced its twin
            assert [r.as_of.isoformat() for r in runs] == ["2024-06-15", "2024-06-30"]
            n_old = s.scalars(
                select(ForecastDriver).where(ForecastDriver.run_id == runs[0].run_id)
            ).all()
            assert n_old == []
        json.dumps(body)  # everything is plain JSON
    finally:
        get_settings.cache_clear()


def test_publish_stops_early_with_a_clear_message(tmp_path):
    from krishicast import publish

    unreachable = create_engine(f"sqlite:///{tmp_path / 'no' / 'such' / 'dir.db'}")
    with pytest.raises(publish.DatabaseUnavailableError, match="Can't reach the database"):
        publish.check_database(unreachable)
    empty = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    with pytest.raises(publish.DatabaseUnavailableError, match="alembic upgrade head"):
        publish.check_database(empty)
    publish.check_database(migrated_engine(tmp_path))  # all tables present: no error


# ---------------------------------------------------------------- static snapshot


def test_static_paths():
    from krishicast.site import static_path

    assert static_path("/api/v1/meta") == "meta.json"
    assert static_path("/api/v1/forecasts/wheat") == "forecasts/wheat.json"
    assert static_path("/api/v1/forecasts/wheat/punjab--ludhiana") == (
        "forecasts/wheat/punjab--ludhiana.json"
    )
    assert static_path("/api/v1/districts/geojson") == "districts/geojson.json"
    assert static_path("/api/v1/districts/punjab--ludhiana/yields?crop=wheat") == (
        "districts/punjab--ludhiana/yields/wheat.json"
    )


def test_export_site_matches_the_api(seeded_engine, tmp_path):
    import tarfile
    import time

    from krishicast import site

    out = tmp_path / "site-data" / "snapshot.tar.gz"
    manifest = site.export_site(seeded_engine, out)
    assert manifest["crops"] == ["wheat"] and manifest["weather_to"] == "2026-12-01"
    with tarfile.open(out) as tar:
        files = {m.name: json.load(tar.extractfile(m)) for m in tar.getmembers()}
    api = TestClient(create_app(seeded_engine))
    # Every file is exactly the API's response for the matching path.
    for path in (
        "/api/v1/meta",
        "/api/v1/crops",
        "/api/v1/accuracy",
        "/api/v1/districts/geojson",
        "/api/v1/forecasts/wheat",
        "/api/v1/forecasts/wheat/punjab--ludhiana",
        "/api/v1/districts/punjab--ludhiana/yields?crop=wheat",
    ):
        assert files[site.static_path(path)] == api.get(path).json(), path
    # Every district on the wheat map has its own page in the snapshot.
    listing = files["forecasts/wheat.json"]["forecasts"]
    assert {f"forecasts/wheat/{r['district_id']}.json" for r in listing} <= set(files)
    assert files["manifest.json"]["files"] == len(files) - 1
    # Same data, same bytes: re-exporting without new forecasts changes nothing.
    first = out.read_bytes()
    time.sleep(1.1)  # a later export of the same forecasts must not differ
    site.export_site(seeded_engine, out)
    assert out.read_bytes() == first


def test_export_refuses_an_empty_database(tmp_path):
    from krishicast import site

    with pytest.raises(RuntimeError, match="krishicast publish"):
        site.export_site(migrated_engine(tmp_path, "empty.db"), tmp_path / "s.tar.gz")

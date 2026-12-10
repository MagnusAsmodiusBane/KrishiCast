"""Static site snapshot and the one-command release.

The public website doesn't call a live server: free API hosts sleep after a few
minutes idle and take about a minute to wake. Instead, ``export-site`` asks the real
FastAPI app (in-process, no network) for every response the website needs and
writes them to one compressed file, ``site-data/snapshot.tar.gz``. The GitHub Pages
workflow unpacks it next to the built website. Because the files come from the API
itself, the static site and the API can't disagree.

``release`` is the laptop routine: refresh recent weather, publish forecasts,
export the snapshot. Commit and push, and GitHub rebuilds the site.
"""

from __future__ import annotations

import gzip
import io
import json
import logging
import tarfile
from collections.abc import Callable
from pathlib import Path

from sqlalchemy.engine import Engine

log = logging.getLogger(__name__)

SNAPSHOT = Path("site-data") / "snapshot.tar.gz"
SNAPSHOT_VERSION = 1


def static_path(api_path: str) -> str:
    """Where an API response lives in the snapshot (the website uses the same rule).

    /api/v1/meta                              -> meta.json
    /api/v1/forecasts/wheat                   -> forecasts/wheat.json
    /api/v1/forecasts/wheat/punjab--ludhiana  -> forecasts/wheat/punjab--ludhiana.json
    /api/v1/districts/geojson                 -> districts/geojson.json
    /api/v1/districts/x/yields?crop=wheat     -> districts/x/yields/wheat.json
    """
    path, _, query = api_path.partition("?")
    rel = path.removeprefix("/api/v1/").strip("/")
    if query.startswith("crop="):
        rel = f"{rel}/{query.removeprefix('crop=')}"
    return f"{rel}.json"


def collect(get: Callable[[str], object]) -> dict[str, object]:
    """Every response the website requests, keyed by API path."""
    out: dict[str, object] = {}

    def fetch(path: str) -> object:
        out[path] = get(path)
        return out[path]

    fetch("/api/v1/meta")
    fetch("/api/v1/accuracy")
    fetch("/api/v1/districts/geojson")
    crops = fetch("/api/v1/crops")
    for crop in crops:  # type: ignore[union-attr]
        if not crop["latest_run"]:
            continue
        name = crop["crop"]
        listing = fetch(f"/api/v1/forecasts/{name}")
        for row in listing["forecasts"]:  # type: ignore[index]
            did = row["district_id"]
            fetch(f"/api/v1/forecasts/{name}/{did}")
            fetch(f"/api/v1/districts/{did}/yields?crop={name}")
    return out


def export_site(engine: Engine, out: Path = SNAPSHOT) -> dict:
    """Write the snapshot; returns its manifest."""
    from fastapi.testclient import TestClient

    from krishicast.api.app import create_app

    client = TestClient(create_app(engine))

    def get(path: str) -> object:
        r = client.get(path)
        if r.status_code != 200:
            raise RuntimeError(f"{path} returned {r.status_code}: {r.text[:200]}")
        return r.json()

    responses = collect(get)
    meta = responses["/api/v1/meta"]
    if not meta["crops_published"]:  # type: ignore[index]
        raise RuntimeError("Nothing is published yet: run `krishicast publish` first.")
    runs = [c["latest_run"] for c in responses["/api/v1/crops"] if c["latest_run"]]  # type: ignore[union-attr,index]
    manifest = {
        "snapshot_version": SNAPSHOT_VERSION,
        # When the forecasts were published (not when this file was written), so
        # exporting the same forecasts twice gives identical bytes.
        "published_at": max(r["created_at"] for r in runs),
        "weather_to": meta["latest_as_of"],  # type: ignore[index]
        "crops": meta["crops_published"],  # type: ignore[index]
        "files": len(responses),
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    # Fixed timestamps and sorted names: the same data gives a byte-identical archive,
    # so re-exporting without new forecasts doesn't create a new commit.
    files = {static_path(p): body for p, body in responses.items()}
    files["manifest.json"] = manifest
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name in sorted(files):
            data = json.dumps(files[name], separators=(",", ":"), sort_keys=True).encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mtime = 0
            tar.addfile(info, io.BytesIO(data))
    # gzip stores a timestamp in its header too: pin it, or every export differs.
    with (
        open(tmp, "wb") as fh,
        gzip.GzipFile(fileobj=fh, mode="wb", compresslevel=9, mtime=0) as gz,
    ):
        gz.write(raw.getvalue())
    tmp.replace(out)  # atomic: a crash never leaves a half-written snapshot
    manifest["bytes"] = out.stat().st_size
    return manifest


def release(
    refresh: bool = True,
    engine: Engine | None = None,
    out: Path = SNAPSHOT,
) -> dict:
    """Refresh recent data, publish forecasts and export the site snapshot.

    Each refresh step may fail (a source is down, no internet); the release carries
    on with the data already on disk and says which step was skipped."""
    from krishicast import publish
    from krishicast.db.session import make_engine

    engine = engine or make_engine()
    publish.check_database(engine)  # before minutes of downloads, not after
    skipped = []
    if refresh:
        from krishicast.data import climate, rain_imd, weather_forecast, weather_power

        steps = [
            ("recent weather (NASA POWER)", lambda: weather_power.run(recent=True)),
            ("rainfall (IMD)", rain_imd.run),
            ("16-day forecast (Open-Meteo)", weather_forecast.run),
            ("El Niño / IOD (NOAA)", climate.run),
        ]
        for name, step in steps:
            log.info("Refreshing %s", name)
            try:
                step()
            except Exception as exc:  # keep going: older data still makes a forecast
                log.warning("Skipped %s: %s", name, exc)
                skipped.append(f"{name}: {str(exc)[:120]}")
    done = publish.run(engine=engine)
    manifest = export_site(engine, out)
    manifest["published"] = done.to_dict("records")
    manifest["skipped"] = skipped
    return manifest

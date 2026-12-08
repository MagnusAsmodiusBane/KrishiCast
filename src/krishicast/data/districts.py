"""District boundaries: download, clean, compute a point to fetch weather for.

Source: the INDIAN-SHAPEFILES project (MIT licence), a modern district GeoJSON
with about 800 districts. The raw file is ~78 MB, so we keep a simplified copy
for the map and store one representative point per district for weather and
soil lookups.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pandas as pd
from shapely.geometry import mapping, shape
from shapely.ops import unary_union

from krishicast.config import get_settings
from krishicast.data import http
from krishicast.data.names import (
    district_id,
    fix_symbol_vowels,
    normalise_district,
    normalise_state,
)

log = logging.getLogger(__name__)

BOUNDARIES_URL = "https://raw.githubusercontent.com/datta07/INDIAN-SHAPEFILES/master/INDIA/INDIA_DISTRICTS.geojson"
RAW_FILENAME = "india_districts.geojson"

# In the source file most Karnataka district names are cut off ("B", "Ch", "Belag",
# "H" twice...). Repair them by checking which district headquarters lies inside
# each polygon. Coordinates are the approximate headquarters (lat, lon).
TRUNCATED_NAME_REPAIRS: dict[str, list[tuple[str, float, float]]] = {
    "KARNATAKA": [
        ("Bagalkote", 16.18, 75.70),
        ("Ballari", 15.14, 76.92),
        ("Belagavi", 15.85, 74.50),
        ("Ramanagara (Bengaluru South)", 12.72, 77.28),  # renamed 2025
        ("Chamarajanagar", 11.92, 76.94),
        ("Chikkaballapura", 13.43, 77.73),
        ("Davanagere", 14.46, 75.92),
        ("Dharwad", 15.46, 75.01),
        ("Hassan", 13.01, 76.10),
        ("Haveri", 14.79, 75.40),
        ("Kolar", 13.14, 78.13),
        ("Yadgir", 16.77, 77.14),
    ]
}


def repair_truncated_name(state: str, district: str, geom) -> str:
    """Return the full name for a known-truncated district name, else the name as is."""
    candidates = TRUNCATED_NAME_REPAIRS.get(str(state).strip().upper())
    if not candidates:
        return district
    stub = fix_symbol_vowels(district).strip().lower()
    matches = [c for c in candidates if c[0].lower().startswith(stub) and c[0].lower() != stub]
    if not matches:
        return district
    from shapely.geometry import Point

    inside = [c for c in matches if geom.contains(Point(c[2], c[1]))]
    if len(inside) == 1:
        return inside[0][0]
    point = geom.representative_point()
    nearest = min(matches, key=lambda c: (c[1] - point.y) ** 2 + (c[2] - point.x) ** 2)
    return nearest[0]


# Simplification tolerance in degrees (~1 km). Small enough to look right on a
# national map, large enough to cut the file to a few MB.
SIMPLIFY_TOLERANCE = 0.01


def download_boundaries(dest: Path | None = None, force: bool = False) -> Path:
    settings = get_settings()
    dest = dest or settings.raw_dir / RAW_FILENAME
    if dest.exists() and not force:
        log.info("Boundaries already downloaded: %s", dest)
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    log.info("Downloading district boundaries (~78 MB)...")
    with http.make_client() as client:
        response = http.get(client, BOUNDARIES_URL)
    dest.write_bytes(response.content)
    return dest


def build_districts(geojson_path: Path) -> tuple[pd.DataFrame, dict]:
    """Return (district table, simplified GeoJSON FeatureCollection).

    Features with no state or district name (disputed slivers) are dropped, and
    features that share a name are merged into one geometry.
    """
    raw = json.loads(Path(geojson_path).read_text())
    groups: dict[str, dict] = {}
    for feature in raw["features"]:
        props = feature.get("properties") or {}
        state, district = props.get("state"), props.get("district")
        if not state or not district or feature.get("geometry") is None:
            continue
        geom = shape(feature["geometry"])
        if not geom.is_valid:
            geom = geom.buffer(0)
        district = repair_truncated_name(state, district, geom)
        if len(str(district).strip()) <= 1:
            continue
        did = district_id(state, district)
        entry = groups.setdefault(
            did,
            {
                "district_id": did,
                "state": normalise_state(state),
                "district": normalise_district(district),
                "name": " ".join(fix_symbol_vowels(district).split()).title(),
                "geoms": [],
            },
        )
        entry["geoms"].append(geom)

    rows, features = [], []
    for entry in groups.values():
        geom = unary_union(entry["geoms"]) if len(entry["geoms"]) > 1 else entry["geoms"][0]
        # A point guaranteed to lie inside the district (a centroid can fall
        # outside crescent-shaped districts or in the sea for coastal ones).
        point = geom.representative_point()
        minx, miny, maxx, maxy = geom.bounds
        if not (60 < minx < 100 and 5 < miny < 40):
            raise ValueError(
                f"Unexpected coordinates for {entry['district_id']}: {geom.bounds}. "
                "Expected longitude/latitude in degrees."
            )
        rows.append(
            {
                "district_id": entry["district_id"],
                "state": entry["state"],
                "district": entry["district"],
                "name": entry["name"],
                "lat": round(point.y, 4),
                "lon": round(point.x, 4),
                "area_km2": round(_approx_area_km2(geom), 1),
            }
        )
        simple = geom.simplify(SIMPLIFY_TOLERANCE, preserve_topology=True)
        features.append(
            {
                "type": "Feature",
                "properties": {"district_id": entry["district_id"], "name": entry["name"]},
                "geometry": _round_coords(mapping(simple)),
            }
        )

    table = pd.DataFrame(rows).sort_values("district_id").reset_index(drop=True)
    collection = {"type": "FeatureCollection", "features": features}
    log.info("Built %d districts from %d raw features", len(table), len(raw["features"]))
    return table, collection


def _approx_area_km2(geom) -> float:
    """Area from degrees, using a cosine-latitude correction (good to a few %)."""
    import math

    lat = geom.representative_point().y
    km_per_deg_lat = 111.32
    km_per_deg_lon = 111.32 * math.cos(math.radians(lat))
    return geom.area * km_per_deg_lat * km_per_deg_lon


def _round_coords(geojson_geom: dict, ndigits: int = 4) -> dict:
    def rnd(obj):
        if isinstance(obj, (list, tuple)):
            if obj and isinstance(obj[0], (int, float)):
                return [round(v, ndigits) for v in obj]
            return [rnd(o) for o in obj]
        return obj

    return {"type": geojson_geom["type"], "coordinates": rnd(geojson_geom["coordinates"])}


def run(force: bool = False) -> pd.DataFrame:
    settings = get_settings()
    settings.ensure_dirs()
    path = download_boundaries(force=force)
    table, collection = build_districts(path)
    from krishicast.data.validate import validate_districts

    validate_districts(table)
    table.to_parquet(settings.processed_dir / "districts.parquet", index=False)
    (settings.processed_dir / "districts.geojson").write_text(json.dumps(collection))
    return table

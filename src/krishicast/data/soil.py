"""Topsoil properties per district from ISRIC SoilGrids 2.0 maps.

Earlier versions queried the SoilGrids REST API one district at a time. ISRIC
has paused that API ("we are currently experiencing issues with the REST API")
and it times out on most requests, so this module uses SoilGrids' Web Coverage
Service (WCS) instead: it downloads each soil map once for all of India, at
about 2.8 km resolution, and averages it over every district polygon.

That is also a better feature: a district-wide average instead of the value at
a single point. India is fetched in 4 tiles per map (7 properties x 3 depths x
4 tiles = 84 requests, about 60 MB in total). Tiles are cached, so an
interrupted run resumes.

GeoTIFFs are read with ``tifffile`` (pure Python), so no GDAL install is needed.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import shapely
from shapely.geometry import shape

from krishicast.config import get_settings
from krishicast.data import http

log = logging.getLogger(__name__)

WCS_URL = "https://maps.isric.org/mapserv"

# SoilGrids property -> (output column, divisor to convert stored integers to the unit).
PROPERTIES: dict[str, tuple[str, float]] = {
    "clay": ("clay_pct", 10),  # g/kg -> %
    "sand": ("sand_pct", 10),
    "silt": ("silt_pct", 10),
    "soc": ("soc_g_kg", 10),  # dg/kg -> g/kg
    "phh2o": ("ph", 10),  # pH x 10 -> pH
    "cec": ("cec_cmol_kg", 10),  # mmol(c)/kg -> cmol(c)/kg
    "nitrogen": ("nitrogen_g_kg", 100),  # cg/kg -> g/kg
}
DEPTHS: dict[str, float] = {"0-5cm": 5, "5-15cm": 10, "15-30cm": 15}  # label -> thickness (cm)
COLUMN_NAMES = {prop: col for prop, (col, _) in PROPERTIES.items()}

# India's bounding box (lon_min, lat_min, lon_max, lat_max), split into 2 x 2 tiles.
INDIA_BBOX = (68.0, 6.0, 98.0, 38.0)
RESOLUTION_DEG = 0.025
TILES_X, TILES_Y = 2, 2
NODATA = -32768
SECONDS_BETWEEN_REQUESTS = 2.0


@dataclass(frozen=True)
class Tile:
    lon_min: float
    lat_min: float
    lon_max: float
    lat_max: float

    @property
    def name(self) -> str:
        return f"{self.lon_min:g}_{self.lat_min:g}"


def tiles() -> list[Tile]:
    lon0, lat0, lon1, lat1 = INDIA_BBOX
    dx, dy = (lon1 - lon0) / TILES_X, (lat1 - lat0) / TILES_Y
    return [
        Tile(lon0 + i * dx, lat0 + j * dy, lon0 + (i + 1) * dx, lat0 + (j + 1) * dy)
        for i in range(TILES_X)
        for j in range(TILES_Y)
    ]


def coverage_params(prop: str, depth: str, tile: Tile) -> dict:
    return {
        "map": f"/map/{prop}.map",
        "SERVICE": "WCS",
        "VERSION": "1.0.0",
        "REQUEST": "GetCoverage",
        "COVERAGE": f"{prop}_{depth}_mean",
        "CRS": "EPSG:4326",
        "BBOX": f"{tile.lon_min},{tile.lat_min},{tile.lon_max},{tile.lat_max}",
        "RESX": RESOLUTION_DEG,
        "RESY": RESOLUTION_DEG,
        "FORMAT": "GEOTIFF_INT16",
    }


def _tile_path(prop: str, depth: str, tile: Tile) -> Path:
    return get_settings().raw_dir / "soilgrids_wcs" / f"{prop}_{depth}_{tile.name}.tif"


def _is_tiff(content: bytes) -> bool:
    return content[:4] in (b"II*\x00", b"MM\x00*")


def download(force: bool = False) -> None:
    folder = get_settings().raw_dir / "soilgrids_wcs"
    folder.mkdir(parents=True, exist_ok=True)
    jobs = [(p, d, t) for p in PROPERTIES for d in DEPTHS for t in tiles()]
    todo = [j for j in jobs if force or not _tile_path(*j).exists()]
    log.info("SoilGrids WCS: %d of %d map tiles to download", len(todo), len(jobs))
    failed = 0
    with http.make_client() as client:
        for i, (prop, depth, tile) in enumerate(todo, 1):
            try:
                response = http.get(client, WCS_URL, params=coverage_params(prop, depth, tile))
                if not _is_tiff(response.content):
                    # WCS errors come back as XML with HTTP 200.
                    raise ValueError(response.text[:300])
                _tile_path(prop, depth, tile).write_bytes(response.content)
            except Exception as exc:
                failed += 1
                log.error("SoilGrids WCS failed for %s %s tile %s: %s", prop, depth, tile.name, exc)
            if i % 12 == 0 or i == len(todo):
                log.info("SoilGrids WCS: %d/%d tiles", i, len(todo))
            time.sleep(SECONDS_BETWEEN_REQUESTS)
    if failed:
        log.warning("%d tiles failed; run `krishicast soil` again to retry them", failed)


@dataclass
class Grid:
    """A raster in lon/lat: values[row, col], row 0 at the north edge."""

    values: np.ndarray  # float, NaN where no data
    lon_min: float
    lat_max: float
    res_x: float
    res_y: float

    def centres(self) -> tuple[np.ndarray, np.ndarray]:
        rows, cols = self.values.shape
        lons = self.lon_min + (np.arange(cols) + 0.5) * self.res_x
        lats = self.lat_max - (np.arange(rows) + 0.5) * self.res_y
        return lons, lats


def read_tile(path: Path, tile: Tile, divisor: float) -> Grid:
    """Read a GeoTIFF tile; georeferencing comes from its GeoTIFF tags when present,
    otherwise from the bounding box that was requested."""
    import tifffile

    with tifffile.TiffFile(path) as tif:
        page = tif.pages[0]
        data = page.asarray().astype("float64")
        tags = {t.name: t.value for t in page.tags.values()}
    data[data == NODATA] = np.nan
    data[data < 0] = np.nan
    rows, cols = data.shape
    scale = tags.get("ModelPixelScaleTag")
    tie = tags.get("ModelTiepointTag")
    if scale and tie:
        res_x, res_y = float(scale[0]), float(scale[1])
        lon_min, lat_max = float(tie[3]), float(tie[4])
    else:
        res_x = (tile.lon_max - tile.lon_min) / cols
        res_y = (tile.lat_max - tile.lat_min) / rows
        lon_min, lat_max = tile.lon_min, tile.lat_max
    return Grid(data / divisor, lon_min, lat_max, res_x, res_y)


def district_means(geometries: dict[str, object], grids: list[Grid]) -> dict[str, float | None]:
    """Mean of all pixel centres inside each district; for districts too small to
    contain a pixel centre, the pixel nearest their interior point."""
    sums = dict.fromkeys(geometries, 0.0)
    counts = dict.fromkeys(geometries, 0)
    for grid in grids:
        lons, lats = grid.centres()
        rows, cols = grid.values.shape
        for did, geom in geometries.items():
            minx, miny, maxx, maxy = geom.bounds
            # Only look at the window of pixels under the district's bounding box.
            c0 = max(0, int(np.floor((minx - grid.lon_min) / grid.res_x)))
            c1 = min(cols, int(np.ceil((maxx - grid.lon_min) / grid.res_x)))
            r0 = max(0, int(np.floor((grid.lat_max - maxy) / grid.res_y)))
            r1 = min(rows, int(np.ceil((grid.lat_max - miny) / grid.res_y)))
            if c0 >= c1 or r0 >= r1:
                continue
            lon_w, lat_w = np.meshgrid(lons[c0:c1], lats[r0:r1])
            inside = shapely.contains_xy(geom, lon_w, lat_w)
            vals = grid.values[r0:r1, c0:c1][inside]
            vals = vals[~np.isnan(vals)]
            sums[did] += float(vals.sum())
            counts[did] += len(vals)

    result: dict[str, float | None] = {}
    for did, geom in geometries.items():
        if counts[did]:
            result[did] = sums[did] / counts[did]
        else:
            point = geom.representative_point()
            result[did] = _nearest_value(grids, point.x, point.y)
    return result


def _nearest_value(grids: list[Grid], lon: float, lat: float) -> float | None:
    for grid in grids:
        rows, cols = grid.values.shape
        col = int((lon - grid.lon_min) / grid.res_x)
        row = int((grid.lat_max - lat) / grid.res_y)
        if 0 <= row < rows and 0 <= col < cols:
            value = grid.values[row, col]
            return None if np.isnan(value) else float(value)
    return None


def build_table(geojson_path: Path) -> pd.DataFrame:
    features = json.loads(geojson_path.read_text())["features"]
    geometries = {f["properties"]["district_id"]: shape(f["geometry"]) for f in features}
    table = pd.DataFrame({"district_id": sorted(geometries)})

    for prop, (column, divisor) in PROPERTIES.items():
        weighted = pd.Series(0.0, index=table["district_id"])
        weight = pd.Series(0.0, index=table["district_id"])
        for depth, thickness in DEPTHS.items():
            grids = [
                read_tile(_tile_path(prop, depth, t), t, divisor)
                for t in tiles()
                if _tile_path(prop, depth, t).exists()
            ]
            if not grids:
                log.warning("No tiles for %s %s; skipping that layer", prop, depth)
                continue
            means = pd.Series(district_means(geometries, grids), dtype="float64")
            has = means.notna()
            weighted[has.index[has]] += means[has] * thickness
            weight[has.index[has]] += thickness
        table[column] = (weighted / weight.replace(0, np.nan)).round(3).to_numpy()
        log.info("Soil: %s done", prop)
    return table


def run(force: bool = False) -> pd.DataFrame:
    settings = get_settings()
    download(force=force)
    table = build_table(settings.processed_dir / "districts.geojson")
    table.to_parquet(settings.processed_dir / "soil.parquet", index=False)
    missing = int(table["clay_pct"].isna().sum())
    log.info("Saved soil for %d districts (%d without data)", len(table), missing)
    return table

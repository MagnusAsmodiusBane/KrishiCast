"""District-average daily rainfall from IMD's 0.25-degree gridded dataset.

The India Meteorological Department interpolates thousands of rain gauges onto a
0.25 x 0.25 degree grid (about 25 km), daily from 1901. It is the reference
rainfall product for India and much more accurate than the ~55 km NASA POWER
point used so far, which can miss a district's drought or flood entirely.

* Past years come as yearly binary files, via ``imdlib`` (about 25 MB a year).
* Years IMD has not yet published as yearly files come from its real-time daily
  files (one small file per day, published with about a day's delay). That is
  also what keeps the current season live.

Every grid cell whose centre lies inside a district is averaged; districts too
small to contain a cell centre use the nearest cell. Island districts outside
IMD's mainland grid get no IMD value, and the feature builder falls back to
NASA POWER rainfall for them.

File format (documented by IMD and used by imdlib): little-endian float32 in C
order (days, 129 latitudes, 135 longitudes); the first value is at 6.5N 66.5E,
longitude varies fastest; -999 marks cells outside the land mask.
"""

from __future__ import annotations

import calendar
import json
import logging
import re
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import shapely
from scipy import sparse
from shapely.geometry import shape

from krishicast.config import get_settings

log = logging.getLogger(__name__)

LON0, LAT0, STEP, NLON, NLAT = 66.5, 6.5, 0.25, 135, 129
MISSING = -999.0
CELL_BYTES = NLON * NLAT * 4
REALTIME_NAME = re.compile(r"rain_ind0\.25_(\d{2})_(\d{2})_(\d{2})\.grd$")


def _imd_dir() -> Path:
    return get_settings().raw_dir / "imd"


def archive_path(year: int) -> Path:
    return _imd_dir() / "rain" / f"{year}.grd"


def realtime_dir() -> Path:
    return _imd_dir() / "realtime"


# --------------------------------------------------------------------------
# Download
# --------------------------------------------------------------------------


YEARLY_ATTEMPTS = 3
RETRY_WAIT_S = (10, 30)
MAX_CONNECTION_FAILURES = 2


class IMDUnreachableError(RuntimeError):
    """The IMD server (or the internet) cannot be reached at all."""


def _is_connection_error(exc: BaseException) -> bool:
    text = f"{type(exc).__name__} {exc}"
    return any(
        marker in text
        for marker in (
            "NameResolution",
            "getaddrinfo",
            "Failed to resolve",
            "ConnectTimeout",
            "Max retries exceeded",
            "Network is unreachable",
            "ConnectionRefused",
        )
    )


def download(start_year: int, end_year: int) -> list[int]:
    """Fetch IMD's yearly files; for years IMD has not published yet, its daily
    real-time files. Files already on disk are skipped, so the run can be resumed.

    Returns the years still missing afterwards (to retry later).
    """
    import time

    import imdlib

    _imd_dir().mkdir(parents=True, exist_ok=True)
    not_published, failed = [], []
    connection_failures = 0
    for year in range(start_year, end_year + 1):
        if _valid_archive(year):
            continue
        for attempt in range(1, YEARLY_ATTEMPTS + 1):
            log.info("IMD rainfall: yearly file for %d (attempt %d)", year, attempt)
            try:
                imdlib.get_data("rain", year, year, fn_format="yearwise", file_dir=str(_imd_dir()))
            except imdlib.DataNotAvailableError:
                not_published.append(year)  # IMD hasn't released this year as a yearly file
                break
            except Exception as exc:
                if _is_connection_error(exc):
                    connection_failures += 1
                    if connection_failures >= MAX_CONNECTION_FAILURES:
                        raise IMDUnreachableError(
                            "Cannot reach imdpune.gov.in (no internet, or the IMD server is "
                            "down). Everything downloaded so far is kept; run "
                            "`krishicast rain` again later to continue."
                        ) from exc
                log.warning("Year %d failed: %s", year, exc)
            if _valid_archive(year):
                connection_failures = 0
                break
            if attempt < YEARLY_ATTEMPTS:
                time.sleep(RETRY_WAIT_S[min(attempt - 1, len(RETRY_WAIT_S) - 1)])
        else:
            failed.append(year)

    # Real-time daily files exist only for recent periods: use them just for
    # years IMD says it has not published yet (normally this year and last).
    yesterday = date.today() - timedelta(days=1)
    for year in not_published:
        start, end = date(year, 1, 1), min(date(year, 12, 31), yesterday)
        if start <= end:
            _download_realtime(start, end)

    if failed:
        log.warning(
            "IMD yearly files still missing for %s (download failed). Run `krishicast rain` "
            "again to retry; finished years are kept.",
            failed,
        )
    return failed


def _download_realtime(start: date, end: date) -> None:
    import imdlib

    folder = realtime_dir()
    folder.mkdir(parents=True, exist_ok=True)
    day = start
    while day <= end:
        # A month at a time, so one unavailable day doesn't stop the rest.
        next_month = (day.replace(day=28) + timedelta(days=4)).replace(day=1)
        month_end = min(end, next_month - timedelta(days=1))
        todo = [
            d
            for d in pd.date_range(day, month_end)
            if not (folder / f"rain_ind0.25_{d:%y_%m_%d}.grd").exists()
        ]
        if todo:
            log.info("IMD rainfall: real-time files %s to %s", day, month_end)
            try:
                imdlib.get_real_data("rain", str(day), str(month_end), file_dir=str(folder))
            except Exception as exc:
                if _is_connection_error(exc):
                    raise IMDUnreachableError(
                        "Cannot reach imdpune.gov.in; run `krishicast rain` again later."
                    ) from exc
                log.warning("Real-time download stopped at %s: %s", day, exc)
        day = month_end + timedelta(days=1)


def coverage(table: pd.DataFrame) -> pd.Series:
    """Days of IMD data per year (counting a day if any district has a value)."""
    days = pd.to_datetime(table["date"]).drop_duplicates()
    return days.groupby(days.dt.year).size()


def _valid_archive(year: int) -> bool:
    path = archive_path(year)
    days = 366 if calendar.isleap(year) else 365
    return path.exists() and path.stat().st_size == days * CELL_BYTES


# --------------------------------------------------------------------------
# Reading and district averages
# --------------------------------------------------------------------------


def read_grd(path: Path) -> np.ndarray:
    """(days, lat, lon) float32 array; -999 becomes NaN."""
    raw = np.fromfile(path, dtype="<f4")
    if raw.size % (NLAT * NLON):
        raise ValueError(f"{path.name}: size is not a whole number of days")
    grid = raw.reshape(-1, NLAT, NLON).astype("float32")
    grid[grid <= MISSING + 1] = np.nan
    return grid


def cell_weights(geometries: dict[str, object]) -> tuple[list[str], sparse.csr_matrix]:
    """Sparse (districts x cells) matrix: 1 where a cell centre is inside a district."""
    lons = LON0 + STEP * np.arange(NLON)
    lats = LAT0 + STEP * np.arange(NLAT)
    lon_grid, lat_grid = np.meshgrid(lons, lats)  # (lat, lon), matching the files
    ids = sorted(geometries)
    rows, cols = [], []
    for r, did in enumerate(ids):
        geom = geometries[did]
        minx, miny, maxx, maxy = geom.bounds
        window = (lon_grid >= minx) & (lon_grid <= maxx) & (lat_grid >= miny) & (lat_grid <= maxy)
        idx = np.flatnonzero(window)
        inside = idx[shapely.contains_xy(geom, lon_grid.ravel()[idx], lat_grid.ravel()[idx])]
        if inside.size == 0:  # small district: nearest cell to an interior point
            p = geom.representative_point()
            j = int(round((p.x - LON0) / STEP))
            i = int(round((p.y - LAT0) / STEP))
            if 0 <= i < NLAT and 0 <= j < NLON:
                inside = np.array([i * NLON + j])
        rows.extend([r] * inside.size)
        cols.extend(inside.tolist())
    matrix = sparse.csr_matrix(
        (np.ones(len(rows), dtype="float32"), (rows, cols)), shape=(len(ids), NLAT * NLON)
    )
    return ids, matrix


def district_daily_means(
    grid: np.ndarray, ids: list[str], weights: sparse.csr_matrix, dates: pd.DatetimeIndex
) -> pd.DataFrame:
    """Average the valid cells of each district for every day."""
    flat = grid.reshape(grid.shape[0], -1)
    valid = ~np.isnan(flat)
    sums = (weights @ np.where(valid, flat, 0.0).T).T  # (days, districts)
    counts = (weights @ valid.astype("float32").T).T
    with np.errstate(invalid="ignore", divide="ignore"):
        means = np.where(counts > 0, sums / counts, np.nan)
    out = pd.DataFrame(means, index=dates, columns=ids)
    out.index.name = "date"
    long = out.reset_index().melt(id_vars="date", var_name="district_id", value_name="precip_imd")
    long = long.dropna(subset=["precip_imd"])
    long["precip_imd"] = long["precip_imd"].astype("float32")
    return long[["district_id", "date", "precip_imd"]]


def _realtime_files() -> dict[date, Path]:
    files = {}
    if realtime_dir().exists():
        for path in realtime_dir().iterdir():
            m = REALTIME_NAME.search(path.name)
            if m and path.stat().st_size == CELL_BYTES:
                yy, mm, dd = (int(g) for g in m.groups())
                files[date(2000 + yy, mm, dd)] = path
    return files


def build_table(geojson_path: Path, start_year: int, end_year: int) -> pd.DataFrame:
    features = json.loads(geojson_path.read_text())["features"]
    geometries = {f["properties"]["district_id"]: shape(f["geometry"]) for f in features}
    ids, weights = cell_weights(geometries)
    covered = int((weights.sum(axis=1) > 0).sum())
    log.info("IMD grid covers %d of %d districts", covered, len(ids))

    frames = []
    realtime = _realtime_files()
    for year in range(start_year, end_year + 1):
        if _valid_archive(year):
            grid = read_grd(archive_path(year))
            dates = pd.date_range(f"{year}-01-01", periods=grid.shape[0], freq="D")
        else:
            days = sorted(d for d in realtime if d.year == year)
            if not days:
                continue
            grid = np.stack([read_grd(realtime[d])[0] for d in days])
            dates = pd.DatetimeIndex(days)
        frames.append(district_daily_means(grid, ids, weights, dates))
    if not frames:
        raise FileNotFoundError("No IMD files found; run the download first.")
    return pd.concat(frames, ignore_index=True)


def run(start_year: int | None = None, end_year: int | None = None) -> pd.DataFrame:
    settings = get_settings()
    start_year = start_year or settings.history_start_year
    end_year = end_year or date.today().year
    missing = download(start_year, end_year)
    table = build_table(settings.processed_dir / "districts.geojson", start_year, end_year)
    table.to_parquet(settings.processed_dir / "rain_imd.parquet", index=False)
    days = coverage(table)
    log.info(
        "Saved %d district-days of IMD rainfall: %d years, %s to %s",
        len(table),
        len(days),
        table["date"].min().date(),
        table["date"].max().date(),
    )
    gaps = [y for y in range(start_year, end_year + 1) if y not in days.index]
    if missing or gaps:
        log.warning(
            "Years without IMD rainfall: %s. The feature builder will keep using NASA POWER "
            "rainfall until every year is present; run `krishicast rain` again to fill them.",
            sorted(set(missing) | set(gaps)),
        )
    return table

"""Crop area, production and yield (APY) from the Ministry of Agriculture (DES).

Get the data yourself (the portal has no stable download API):

* India Data Portal (indiadataportal.com) -> "Crop Wise Area Production Yield",
  district level, 1997-2023 (a single ~64 MB CSV of the same DES data), or
* data.desagri.gov.in -> Crop APY report -> export district-wise data as CSV/XLSX
  (all states, all seasons, the six crops in ``config/crops.yaml``), or
* the cleaned per-crop files on dataful.in (same source, 1997-98 onwards), or
* the older data.gov.in "District-wise, season-wise crop production statistics"
  CSV (1997-2015).

Put any number of these files in ``data/raw/apy/``. Column names differ between
exports, so they are mapped through ``COLUMN_ALIASES``.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

import numpy as np
import pandas as pd

from krishicast.config import CropConfig, get_settings, load_crop_config

log = logging.getLogger(__name__)

COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "state": ("state", "state_name", "state name"),
    "district": ("district", "district_name", "district name"),
    "year": ("year", "crop_year", "crop year", "fiscal_year", "fiscal year"),
    "season": ("season",),
    "crop": ("crop", "crop_name", "crop name"),
    "area": ("area", "area_ha", "area (hectare)"),
    "production": ("production", "production_t", "production (tonnes)"),
    "area_units": ("area units", "area_units", "area_unit", "area unit"),
    "production_units": (
        "production units",
        "production_units",
        "production_unit",
        "production unit",
    ),
}
REQUIRED = ("state", "district", "year", "season", "crop", "area", "production")

_YEAR = re.compile(r"(19|20)\d{2}")


def read_apy_file(path: Path) -> pd.DataFrame:
    """Read one APY export and rename its columns to the standard names."""
    if path.suffix.lower() in (".xlsx", ".xls"):
        df = pd.read_excel(path)
    else:
        df = pd.read_csv(path, low_memory=False)
    lookup = {}
    for col in df.columns:
        name = str(col).strip().lower()
        lookup[name] = col
        # India Data Portal headers look like "State Name (state_name)".
        bracket = re.search(r"\(([a-z0-9_ ]+)\)\s*$", name)
        if bracket:
            lookup.setdefault(bracket.group(1).strip(), col)
    rename = {}
    for std, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            if alias in lookup:
                rename[lookup[alias]] = std
                break
    df = df.rename(columns=rename)
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise ValueError(
            f"{path.name}: missing columns {missing}. Found {list(df.columns)}. "
            "Add the export's column names to COLUMN_ALIASES in yields.py."
        )
    keep = [c for c in COLUMN_ALIASES if c in df.columns]
    df = df[keep].copy()
    df["source_file"] = path.name
    return df


def parse_year(value) -> int | None:
    """'1997-98', '1997 - 1998', 1997 and 1997.0 all become 1997."""
    if pd.isna(value):
        return None
    match = _YEAR.search(str(value))
    return int(match.group(0)) if match else None


def clean_apy(raw: pd.DataFrame, crops: CropConfig) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Standardise units, keep the configured crops and seasons.

    Returns (clean rows, rejected rows with a ``reason`` column).
    """
    df = raw.copy()
    df["season"] = df["season"].astype(str).str.split().str.join(" ").str.title()
    df["crop_raw"] = df["crop"].astype(str).str.split().str.join(" ")
    df["year"] = df["year"].map(parse_year)
    df["area"] = pd.to_numeric(df["area"], errors="coerce")
    df["production"] = pd.to_numeric(df["production"], errors="coerce")

    spec_by_raw = {name: crops.crop_for_name(name) for name in df["crop_raw"].unique()}
    df["crop"] = df["crop_raw"].map(lambda n: spec_by_raw[n].key if spec_by_raw[n] else None)
    df = df[df["crop"].notna()].copy()

    rejected = []

    def reject(mask: pd.Series, reason: str) -> None:
        nonlocal df
        if mask.any():
            bad = df[mask].copy()
            bad["reason"] = reason
            rejected.append(bad)
            df = df[~mask].copy()

    season_ok = df.apply(lambda r: r["season"] in crops.crops[r["crop"]].seasons, axis=1)
    df = df[season_ok].copy()  # other seasons are out of scope, not errors

    reject(df["year"].isna(), "unparseable year")
    reject(df["area"].isna() | (df["area"] <= 0), "missing or zero area")
    reject(df["production"].isna(), "missing production")

    if "area_units" in df.columns:
        units = df["area_units"].fillna("").astype(str).str.strip().str.lower()
        reject(~units.isin(["hectare", "hectares", "ha", "", "nan"]), "unknown area unit")

    df["production_t"] = df.apply(lambda r: _to_tonnes(r, crops), axis=1)
    reject(df["production_t"].isna(), "unknown production unit")

    df["year"] = df["year"].astype(int)
    df = df.rename(columns={"area": "area_ha"})
    cols = ["state", "district", "crop", "season", "year", "area_ha", "production_t"]
    rejected_df = pd.concat(rejected, ignore_index=True) if rejected else pd.DataFrame()
    return df[cols].reset_index(drop=True), rejected_df


def _to_tonnes(row: pd.Series, crops: CropConfig) -> float | None:
    spec = crops.crops[row["crop"]]
    unit = str(row.get("production_units", "nan")).strip().lower()
    if unit in ("nan", "", "none") or spec.force_production_unit:
        unit = spec.production_unit
    if unit in ("tonnes", "tonne", "tons", "ton", "t"):
        return float(row["production"])
    if unit in ("bales", "bale"):
        return float(row["production"]) * crops.bale_tonnes
    return None


MIN_AREA_HA = 100.0
MIN_YIELD_T_HA = 0.01
LOCAL_WINDOW_YEARS = 7  # centred: 3 years either side
HIGH_RATIO = 3.0  # above this multiple of the local median -> error
SUSPECT_LOW_RATIO = 0.2  # below this fraction of the local median -> kept, but flagged


def aggregate_and_flag(
    df: pd.DataFrame, crops: CropConfig, key: str = "district_id"
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Sum seasons (e.g. autumn + winter rice) per district-year, compute yield,
    remove clear errors and flag doubtful lows.

    Removed (returned as outliers, with a reason):
      * zero production with non-zero area (how missing values often appear)
      * area under 100 ha: yields on tiny areas are too noisy to learn from
      * yield above the crop's plausible maximum, or below 0.01 t/ha
      * yield more than 3x the *local* median (the same district and crop,
        3 years either side). A local median follows the long-run upward trend,
        so 4 t/ha wheat in 2020 is not judged against 1.3 t/ha in 1998.

    Kept but flagged ``quality_flag = "suspect_low"``: yields under a fifth of the
    local median. Droughts, floods and cyclones really do cause these (Saurashtra
    groundnut in 2000 and 2012, Kendrapara rice after the 1999 cyclone), but so do
    reporting errors, so the model phase can train with and without them.
    """
    agg = (
        df.groupby([key, "crop", "year"], as_index=False)
        .agg(area_ha=("area_ha", "sum"), production_t=("production_t", "sum"))
        .sort_values([key, "crop", "year"])
        .reset_index(drop=True)
    )
    agg["yield_t_ha"] = agg["production_t"] / agg["area_ha"]

    hi = agg["crop"].map(lambda c: crops.crops[c].yield_bounds_t_ha[1])
    valid = (agg["production_t"] > 0) & (agg["area_ha"] >= MIN_AREA_HA)
    local = (
        agg["yield_t_ha"]
        .where(valid)
        .groupby([agg[key], agg["crop"]])
        .transform(lambda s: s.rolling(LOCAL_WINDOW_YEARS, center=True, min_periods=3).median())
    )
    overall = agg["yield_t_ha"].where(valid).groupby([agg[key], agg["crop"]]).transform("median")
    ratio = agg["yield_t_ha"] / local.fillna(overall).replace(0, np.nan)

    reason = pd.Series(pd.NA, index=agg.index, dtype="object")

    def mark(mask: pd.Series, text: str) -> None:
        reason[reason.isna() & mask] = text

    mark(agg["production_t"] <= 0, "zero production (likely missing)")
    mark(agg["area_ha"] < MIN_AREA_HA, "area under 100 ha")
    mark(agg["yield_t_ha"] > hi, "above crop maximum")
    mark(agg["yield_t_ha"] < MIN_YIELD_T_HA, "below 0.01 t/ha")
    mark(ratio > HIGH_RATIO, "over 3x local median")

    outliers = agg[reason.notna()].assign(reason=reason[reason.notna()])
    clean = agg[reason.isna()].copy()
    clean["quality_flag"] = np.where(ratio[clean.index] < SUSPECT_LOW_RATIO, "suspect_low", None)
    clean["yield_t_ha"] = clean["yield_t_ha"].round(4)
    return clean.reset_index(drop=True), outliers.reset_index(drop=True)


def load_raw_files(folder: Path) -> pd.DataFrame:
    files = sorted(p for p in folder.glob("*") if p.suffix.lower() in (".csv", ".xlsx", ".xls"))
    if not files:
        raise FileNotFoundError(
            f"No APY files in {folder}. Download district-wise crop data "
            "(see the docstring of krishicast/data/yields.py) and put it there."
        )
    frames = [read_apy_file(p) for p in files]
    log.info("Read %d APY files, %d rows", len(files), sum(len(f) for f in frames))
    return pd.concat(frames, ignore_index=True)


def run() -> pd.DataFrame:
    """Read, clean, match districts, aggregate and save ``crop_yield.parquet``."""
    from krishicast.data.crosswalk import match_districts
    from krishicast.data.validate import validate_yields

    settings = get_settings()
    settings.ensure_dirs()
    crops = load_crop_config()
    districts = pd.read_parquet(settings.processed_dir / "districts.parquet")

    raw = load_raw_files(settings.raw_dir / "apy")
    clean, rejected = clean_apy(raw, crops)

    mapping = match_districts(clean, districts)
    mapping.to_csv(settings.interim_dir / "district_matches.csv", index=False)
    unmatched = mapping[mapping["district_id"].isna()]
    unmatched.to_csv(settings.interim_dir / "unmatched_districts.csv", index=False)

    merged = clean.merge(mapping[["state", "district", "district_id"]], on=["state", "district"])
    lost = merged["district_id"].isna()
    if lost.any():
        log.warning(
            "%d rows (%d districts) could not be matched; see unmatched_districts.csv",
            int(lost.sum()),
            len(unmatched),
        )
    merged = merged[~lost]

    final, outliers = aggregate_and_flag(merged, crops)
    validate_yields(final)

    pd.concat([rejected, outliers.assign(stage="outlier")], ignore_index=True).to_csv(
        settings.interim_dir / "yield_rejected_rows.csv", index=False
    )
    final.to_parquet(settings.processed_dir / "crop_yield.parquet", index=False)
    log.info(
        "Saved %d district-crop-years (%d flagged suspect_low); "
        "%d rows rejected at cleaning, %d removed as errors",
        len(final),
        int((final["quality_flag"] == "suspect_low").sum()),
        len(rejected),
        len(outliers),
    )
    return final

"""Explain each forecast in plain words: which conditions pushed it up or down.

LightGBM computes exact TreeSHAP values (``pred_contrib``): for every forecast,
how much each input moved the prediction away from the district's trend. They
add up exactly: trend + sum of contributions = forecast. Here they are converted
to t/ha and given readable names, for example::

    Rain at flowering: 31 % below normal            -0.21 t/ha
    Hot days during grain fill: 4 more than normal  -0.09 t/ha

Non-weather inputs are grouped (recent yield history, soil, location, crop).
"""

from __future__ import annotations

import pandas as pd

STAGE_NAMES = {
    "sowing": "at sowing",
    "vegetative": "during early growth",
    "flowering": "at flowering",
    "grain_fill": "during grain fill",
    "season": "over the season",
}

# variable suffix -> (label, formatter of the value)
WEATHER_VARS: dict[str, tuple[str, callable]] = {
    "precip_mm_pct": ("Rain", lambda v: f"{abs(v):.0f}% {'above' if v >= 0 else 'below'} normal"),
    "tmax_mean_anom": ("Daytime temperature", lambda v: f"{v:+.1f} °C vs normal"),
    "tmin_mean_anom": ("Night temperature", lambda v: f"{v:+.1f} °C vs normal"),
    "gdd_anom": ("Growing heat (degree days)", lambda v: f"{v:+.0f} vs normal"),
    "hot_days_anom": (
        "Hot days",
        lambda v: (
            "about normal"
            if round(abs(v)) == 0
            else f"{abs(v):.0f} {'more' if v >= 0 else 'fewer'} than normal"
        ),
    ),
    "dry_spell_max_anom": ("Longest dry spell", lambda v: f"{v:+.0f} days vs normal"),
    "radiation_mean_anom": ("Sunshine", lambda v: f"{v:+.1f} MJ/m² per day vs normal"),
    "rh_mean_anom": ("Humidity", lambda v: f"{v:+.0f} points vs normal"),
    "soil_wetness_mean_anom": ("Soil moisture", lambda v: f"{v:+.2f} vs normal"),
    # raw (not relative) weather, if a model uses it
    "precip_mm": ("Rain", lambda v: f"{v:.0f} mm"),
    "tmax_mean": ("Daytime temperature", lambda v: f"{v:.1f} °C"),
    "tmin_mean": ("Night temperature", lambda v: f"{v:.1f} °C"),
    "gdd": ("Growing heat (degree days)", lambda v: f"{v:.0f}"),
    "hot_days": ("Hot days", lambda v: f"{v:.0f} days"),
    "dry_spell_max": ("Longest dry spell", lambda v: f"{v:.0f} days"),
    "radiation_mean": ("Sunshine", lambda v: f"{v:.1f} MJ/m² per day"),
    "rh_mean": ("Humidity", lambda v: f"{v:.0f} %"),
    "soil_wetness_mean": ("Soil moisture", lambda v: f"{v:.2f}"),
}

GROUPS = {
    "trend_pred": "Recent yield history",
    "yield_lag1": "Recent yield history",
    "yield_mean5": "Recent yield history",
    "area_lag1_log": "Area sown last year",
    "lat": "Location",
    "lon": "Location",
    "state": "Location",
}
SOIL_PREFIXES = ("clay", "sand", "silt", "soc", "ph", "cec", "nitrogen")


def describe(feature: str, value) -> tuple[str, str]:
    """(driver name, detail) for one input."""
    for stage, stage_text in STAGE_NAMES.items():
        if feature.startswith(f"{stage}_"):
            var = feature[len(stage) + 1 :]
            # longest suffix first, so "precip_mm_pct" wins over "precip_mm"
            for suffix in sorted(WEATHER_VARS, key=len, reverse=True):
                if var == suffix:
                    label, fmt = WEATHER_VARS[suffix]
                    detail = fmt(value) if pd.notna(value) else "no data"
                    return f"{label} {stage_text}", detail
            return f"{var} {stage_text}", str(value)
    if feature.startswith(("nino34", "dmi")):
        return "El Niño / Indian Ocean Dipole", ""
    if feature in GROUPS:
        return GROUPS[feature], ""
    if feature.startswith(SOIL_PREFIXES):
        return "Soil", ""
    return feature, ""


USUAL = "Usual adjustment for this crop"
OTHER = "Other smaller effects"


def _rain_detail(feature: str, row: pd.Series) -> str | None:
    """'0 mm (normal ~12 mm)': clearer than '100% below normal' when normals are tiny."""
    raw, pct = row.get(feature.removesuffix("_pct")), row.get(feature)
    if raw is None or pd.isna(raw) or pd.isna(pct) or pct <= -100:
        normal = None
    else:
        normal = raw / (1 + pct / 100)
    if raw is None or pd.isna(raw):
        return None
    if normal is None:
        return f"{raw:.0f} mm (normally some rain)"
    return f"{raw:.0f} mm vs normal {normal:.0f} mm ({pct:+.0f}%)"


def _history_detail(row: pd.Series) -> str:
    lag1, mean5 = row.get("yield_lag1"), row.get("yield_mean5")
    lag = int(row.get("history_lag", 1) or 1) if pd.notna(row.get("history_lag", 1)) else 1
    parts = []
    if lag1 is not None and pd.notna(lag1):
        when = "last year" if lag == 1 else f"{int(row['year']) - lag}"
        parts.append(f"{when} {lag1:.2f}")
    if mean5 is not None and pd.notna(mean5):
        parts.append(f"5-yr avg {mean5:.2f}")
    return (", ".join(parts) + " t/ha") if parts else ""


def drivers(contributions: pd.Series, row: pd.Series, top: int = 5) -> pd.DataFrame:
    """Drivers of one forecast, largest effect first, adding up exactly.

    ``contributions`` is one row of ``model.contributions(...)`` (t/ha);
    ``row`` is the matching feature-table row (for the values to describe).
    The model's average adjustment (``base``) and the crop's own effect are shown
    together; everything outside the top ``top`` is folded into one line, so the
    impacts always sum to forecast - trend.
    """
    records: dict[str, dict] = {}
    for feature, impact in contributions.items():
        if feature in ("base", "crop"):
            name, detail = USUAL, ""
        else:
            name, detail = describe(feature, row.get(feature))
            if feature.endswith("precip_mm_pct"):
                detail = _rain_detail(feature, row) or detail
            elif name == "Recent yield history":
                detail = _history_detail(row)
        rec = records.setdefault(name, {"driver": name, "detail": detail, "impact_t_ha": 0.0})
        rec["impact_t_ha"] += float(impact)
        if detail and not rec["detail"]:
            rec["detail"] = detail
    table = pd.DataFrame(records.values())
    table = table.reindex(table["impact_t_ha"].abs().sort_values(ascending=False).index)
    head, rest = table.head(top), table.iloc[top:]
    if len(rest):
        other = {
            "driver": OTHER,
            "detail": f"{len(rest)} more",
            "impact_t_ha": rest["impact_t_ha"].sum(),
        }
        head = pd.concat([head, pd.DataFrame([other])])
    return head.reset_index(drop=True)


# Weather variable (stage feature without the stage) -> group shown on the website.
WEATHER_GROUPS = {
    "precip_mm": "Rain",
    "tmax_mean": "Daytime temperature",
    "tmin_mean": "Night temperature",
    "gdd": "Growing heat",
    "hot_days": "Heat stress",
    "dry_spell_max": "Dry spells",
    "radiation_mean": "Sunshine",
    "rh_mean": "Humidity",
    "soil_wetness_mean": "Soil moisture",
}


def _weather_group(feature: str) -> tuple[str, str] | None:
    """(group, stage) for a stage-weather feature, else None."""
    for stage in STAGE_NAMES:
        if feature.startswith(f"{stage}_"):
            var = feature[len(stage) + 1 :].removesuffix("_pct").removesuffix("_anom")
            if var in WEATHER_GROUPS:
                return WEATHER_GROUPS[var], stage
    return None


def grouped_drivers(contributions: pd.Series, row: pd.Series, top: int = 6) -> pd.DataFrame:
    """Like :func:`drivers`, but each weather variable is one line across all stages
    ("Rain: mostly at flowering, 204 mm vs normal 109 mm (+87%)"), so ~50 inputs
    become ~10 readable lines. Impacts still add up to forecast - trend."""
    records: dict[str, dict] = {}
    best: dict[str, tuple[float, str]] = {}  # weather group -> (largest |impact|, feature)
    for feature, impact in contributions.items():
        wg = _weather_group(feature)
        if feature in ("base", "crop"):
            name, detail = USUAL, ""
        elif wg:
            name, detail = wg[0], ""
            if abs(impact) > best.get(name, (-1.0, ""))[0]:
                best[name] = (abs(impact), feature)
        else:
            name, detail = describe(feature, row.get(feature))
            if name == "Recent yield history":
                detail = _history_detail(row)
        rec = records.setdefault(name, {"driver": name, "detail": detail, "impact_t_ha": 0.0})
        rec["impact_t_ha"] += float(impact)
        if detail and not rec["detail"]:
            rec["detail"] = detail
    for name, (_, feature) in best.items():
        stage = _weather_group(feature)[1]
        _, detail = describe(feature, row.get(feature))
        if feature.endswith("precip_mm_pct"):
            detail = _rain_detail(feature, row) or detail
        where = "over the whole season" if stage == "season" else f"mostly {STAGE_NAMES[stage]}"
        records[name]["detail"] = f"{where}: {detail}" if detail else where
    table = pd.DataFrame(records.values())
    table = table.reindex(table["impact_t_ha"].abs().sort_values(ascending=False).index)
    head, rest = table.head(top), table.iloc[top:]
    if len(rest):
        other = {
            "driver": OTHER,
            "detail": f"{len(rest)} more",
            "impact_t_ha": rest["impact_t_ha"].sum(),
        }
        head = pd.concat([head, pd.DataFrame([other])])
    return head.reset_index(drop=True)


def summary(contributions: pd.DataFrame, table: pd.DataFrame) -> pd.DataFrame:
    """Average absolute effect of each driver across many forecasts (global view)."""
    names = {c: describe(c, None)[0] for c in contributions.columns if c not in ("base", "crop")}
    # Sum signed contributions within a driver first, then take the size: correlated
    # inputs in one group (last year's yield vs the trend) often push in opposite
    # directions, and adding their absolute values would overstate the group.
    grouped = (
        contributions.drop(columns=["base", "crop"], errors="ignore").T.groupby(names).sum().T.abs()
    )
    out = grouped.mean().sort_values(ascending=False).rename("mean_abs_impact_t_ha").to_frame()
    out["share"] = out["mean_abs_impact_t_ha"] / out["mean_abs_impact_t_ha"].sum()
    out.index.name = "driver"
    return out


def format_forecast(
    row: pd.Series, pred: float, lower: float | None, upper: float | None, top: pd.DataFrame
) -> str:
    lines = [
        f"{row['district_id']}  {row['crop']}  {int(row['year'])}",
        f"  Trend: {row['trend_pred']:.2f} t/ha   Forecast: {pred:.2f} t/ha"
        + (f"   80% range: {lower:.2f}-{upper:.2f} t/ha" if lower is not None else ""),
    ]
    if pd.notna(row.get("yield_t_ha")):
        lines.append(f"  Actual: {row['yield_t_ha']:.2f} t/ha")
    lines.append("  Why:")
    for r in top.itertuples():
        label = f"{r.driver}: {r.detail}" if r.detail else r.driver
        lines.append(f"    {label:<62} {r.impact_t_ha:+.2f} t/ha")
    lines.append(f"    {'Total change from trend':<62} {pred - row['trend_pred']:+.2f} t/ha")
    return "\n".join(lines)


def run(
    district: str | None = None,
    crop: str | None = None,
    year: int | None = None,
    models_dir=None,
    reports_dir=None,
) -> str:
    """Explain one forecast (district + crop [+ year]), or with no arguments write
    ``reports/drivers.md`` (global view) and ``reports/explanations_sample.md``
    (the year's largest predicted drops and gains)."""
    import json

    from krishicast.config import get_settings
    from krishicast.ml.evaluate import evaluable
    from krishicast.ml.intervals import apply_intervals
    from krishicast.ml.models import SavedLightGBM
    from krishicast.ml.train import MODELS_DIR, REPORTS_DIR

    models_dir = models_dir or MODELS_DIR
    reports_dir = reports_dir or REPORTS_DIR
    model = SavedLightGBM.load(models_dir)
    table = evaluable(pd.read_parquet(get_settings().processed_dir / "features.parquet"))
    intervals_path = models_dir / "intervals.json"
    quantiles = (
        {k: tuple(v) for k, v in json.loads(intervals_path.read_text())["quantiles"].items()}
        if intervals_path.exists()
        else None
    )

    def forecast(rows: pd.DataFrame) -> pd.DataFrame:
        rows = rows.assign(pred=model.predict(rows))
        if quantiles:
            rows = apply_intervals(rows, quantiles)
        return rows

    if district:
        rows = table[table["district_id"] == district]
        if crop:
            rows = rows[rows["crop"] == crop]
        if rows.empty:
            raise ValueError(f"No rows for {district} {crop or ''}; check the id with `districts`.")
        rows = rows[rows["year"] == (year or rows["year"].max())]
        rows = forecast(rows)
        contrib = model.contributions(rows)
        return "\n\n".join(
            format_forecast(
                r, r["pred"], r.get("lower"), r.get("upper"), drivers(contrib.loc[i], r)
            )
            for i, r in rows.iterrows()
        )

    latest = int(year or table["year"].max())
    rows = forecast(table[table["year"] == latest])
    contrib = model.contributions(rows)
    reports_dir.mkdir(parents=True, exist_ok=True)
    glob = summary(contrib, rows)
    lines = [
        f"## What drives the forecasts ({latest}, {len(rows):,} district-crop forecasts)",
        "",
        "Average absolute effect on a forecast, in t/ha (TreeSHAP).",
        "",
        "| driver | mean abs impact (t/ha) | share |",
        "|---|---|---|",
    ]
    lines += [
        f"| {d} | {r.mean_abs_impact_t_ha:.3f} | {r.share:.1%} |"
        for d, r in glob.head(20).iterrows()
    ]
    (reports_dir / "drivers.md").write_text("\n".join(lines) + "\n")

    rows = rows.assign(change=rows["pred"] - rows["trend_pred"])
    picks = pd.concat([rows.nsmallest(5, "change"), rows.nlargest(5, "change")])
    blocks = [
        format_forecast(r, r["pred"], r.get("lower"), r.get("upper"), drivers(contrib.loc[i], r))
        for i, r in picks.iterrows()
    ]
    header = f"## Largest predicted drops and gains vs trend, {latest}\n\n```text\n"
    (reports_dir / "explanations_sample.md").write_text(header + "\n\n".join(blocks) + "\n```\n")
    return f"Wrote reports/drivers.md and reports/explanations_sample.md for {latest}."

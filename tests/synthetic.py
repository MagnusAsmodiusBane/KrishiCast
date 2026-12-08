"""A small synthetic world with a known answer, for testing the ML pipeline.

Yields are generated as: district trend + a hidden weather effect + noise.

* wheat loses 0.08 t/ha for every February day above 32 C (terminal heat at flowering)
* rice gains 0.003 t/ha per mm of June-October rain above the district's normal,
  and monsoon rain is lower in El Nino years

A pipeline that works (right season windows, no leakage) must find these effects
and beat the trend baseline clearly. A broken one will not.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

YEARS = range(1997, 2024)


def make_world(n_districts: int = 24, seed: int = 0) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    states = ["ALPHA", "BETA", "GAMMA"]
    districts = pd.DataFrame(
        {
            "district_id": [f"{states[i % 3].lower()}--d{i:02d}" for i in range(n_districts)],
            "state": [states[i % 3] for i in range(n_districts)],
            "district": [f"D{i:02d}" for i in range(n_districts)],
            "name": [f"D{i:02d}" for i in range(n_districts)],
            "lat": rng.uniform(15, 30, n_districts).round(3),
            "lon": rng.uniform(72, 88, n_districts).round(3),
            "area_km2": rng.uniform(2000, 6000, n_districts).round(1),
        }
    )

    # Monthly climate indices with persistence.
    months = pd.period_range("1995-01", "2024-12", freq="M")
    nino = np.zeros(len(months))
    dmi = np.zeros(len(months))
    for i in range(1, len(months)):
        nino[i] = 0.9 * nino[i - 1] + rng.normal(0, 0.35)
        dmi[i] = 0.7 * dmi[i - 1] + rng.normal(0, 0.25)
    climate = pd.concat(
        [
            pd.DataFrame(
                {"index_name": name, "year": months.year, "month": months.month, "value": vals}
            )
            for name, vals in (("nino34", nino), ("dmi", dmi))
        ],
        ignore_index=True,
    )
    nino_jjas = (
        climate[(climate.index_name == "nino34") & climate.month.isin([6, 7, 8, 9])]
        .groupby("year")["value"]
        .mean()
    )

    # Daily weather.
    dates = pd.date_range("1996-01-01", "2024-06-30", freq="D")
    doy = dates.day_of_year.to_numpy()
    frames = []
    for d in districts.itertuples():
        seasonal = 31 + 6 * np.sin(2 * np.pi * (doy - 80) / 365)  # peaks in May
        year_anom = pd.Series(rng.normal(0, 2.2, len(YEARS) + 3), index=range(1995, 2025))
        month_anom = rng.normal(0, 1.2, (2025 - 1995, 12))
        anom = (
            year_anom.reindex(dates.year).to_numpy()
            + month_anom[dates.year - 1995, dates.month - 1]
        )
        tmax = seasonal + anom + rng.normal(0, 1.5, len(dates)) + (d.lat - 22) * -0.2
        monsoon = np.isin(dates.month, [6, 7, 8, 9])
        factor = 1 - 0.25 * nino_jjas.reindex(dates.year).fillna(0).to_numpy()
        wet = rng.random(len(dates)) < np.where(monsoon, 0.55, 0.08)
        precip = np.where(wet, rng.gamma(2.0, 6.0, len(dates)) * np.where(monsoon, factor, 1), 0)
        frames.append(
            pd.DataFrame(
                {
                    "district_id": d.district_id,
                    "date": dates,
                    "tmax": tmax.astype("float32"),
                    "tmin": (tmax - 11 + rng.normal(0, 1, len(dates))).astype("float32"),
                    "precip": precip.clip(0).astype("float32"),
                    "radiation": (18 + rng.normal(0, 2, len(dates))).astype("float32"),
                    "rh": (60 + 25 * monsoon + rng.normal(0, 5, len(dates))).clip(5, 100),
                    "soil_wetness": (0.4 + 0.3 * monsoon).astype("float32"),
                }
            )
        )
    weather = pd.concat(frames, ignore_index=True)
    weather["rh"] = weather["rh"].astype("float32")

    # Yields with hidden weather effects.
    w = weather.assign(year=weather["date"].dt.year, month=weather["date"].dt.month)
    feb_hot = (
        w[w.month == 2].groupby(["district_id", "year"])["tmax"].apply(lambda t: (t > 32).sum())
    )
    kharif_rain = w[w.month.isin([6, 7, 8, 9, 10])].groupby(["district_id", "year"])["precip"].sum()
    rain_anom = kharif_rain - kharif_rain.groupby(level=0).transform("mean")

    rows = []
    for d in districts.itertuples():
        base_wheat, base_rice = rng.uniform(1.8, 3.2), rng.uniform(1.5, 3.0)
        for year in YEARS:
            t = year - 1997
            hot = feb_hot.get((d.district_id, year + 1), 0)  # wheat sown in Nov, flowers next Feb
            wheat = base_wheat + 0.04 * t - 0.08 * hot + rng.normal(0, 0.12)
            rice = base_rice + 0.03 * t + 0.003 * rain_anom.get((d.district_id, year), 0)
            rice += rng.normal(0, 0.12)
            for crop, value in (("wheat", wheat), ("rice", rice)):
                area = rng.uniform(20_000, 120_000)
                value = max(value, 0.3)
                rows.append((d.district_id, crop, year, area, area * value, value, None))
    yields = pd.DataFrame(
        rows,
        columns=[
            "district_id",
            "crop",
            "year",
            "area_ha",
            "production_t",
            "yield_t_ha",
            "quality_flag",
        ],
    )
    # Wheat sown in 2023 is not harvested until 2024; drop it, as real data would.
    yields = yields[~((yields.crop == "wheat") & (yields.year == 2023))].reset_index(drop=True)

    soil = pd.DataFrame(
        {
            "district_id": districts["district_id"],
            "clay_pct": rng.uniform(10, 50, n_districts),
            "sand_pct": rng.uniform(10, 60, n_districts),
            "silt_pct": rng.uniform(10, 40, n_districts),
            "soc_g_kg": rng.uniform(2, 20, n_districts),
            "ph": rng.uniform(5.5, 8.5, n_districts),
            "cec_cmol_kg": rng.uniform(5, 40, n_districts),
            "nitrogen_g_kg": rng.uniform(0.5, 2.5, n_districts),
        }
    )
    soil.loc[0, soil.columns[1:]] = np.nan  # one district with no soil data, as in reality
    return {
        "yields": yields,
        "weather": weather,
        "climate": climate,
        "soil": soil,
        "districts": districts,
    }

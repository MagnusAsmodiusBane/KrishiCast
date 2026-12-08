"""Compare model setups side by side under the same year-by-year evaluation.

Each experiment changes one thing relative to the previous or to ``C``, so the
table shows what each change is worth. Results go to ``reports/experiments.md``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

import pandas as pd

from krishicast.ml.evaluate import metrics_table, rolling_predictions
from krishicast.ml.models import FeatureSet, LightGBMModel, PerCropModel, Trend

log = logging.getLogger(__name__)

STRONG_REGULARISATION = {
    "num_leaves": 15,
    "min_child_samples": 200,
    "colsample_bytree": 0.5,
    "reg_lambda": 5.0,
    "n_estimators": 500,
}


@dataclass(frozen=True)
class Experiment:
    name: str
    description: str
    make: Callable[[], object]


def _lgbm(
    features: FeatureSet, weighted: bool, per_crop: bool = False, **param_overrides
) -> Callable[[], object]:
    def make():
        model = LightGBMModel(features=features, area_weighted=weighted)
        model.params = {**model.params, **param_overrides}
        return PerCropModel(template=model) if per_crop else model

    return make


ANOMALIES = FeatureSet(raw_weather=False)
NO_CLIMATE = FeatureSet(raw_weather=False, climate=False)
NO_CLIMATE_NO_STATE = FeatureSet(raw_weather=False, climate=False, state=False)
MORE_CAPACITY = {
    "num_leaves": 63,
    "min_child_samples": 20,
    "n_estimators": 1200,
    "learning_rate": 0.02,
}

ROUND_1 = [
    Experiment("trend", "Baseline: the district's own trend", Trend),
    Experiment(
        "A_raw",
        "LightGBM, raw weather (the first model)",
        _lgbm(FeatureSet(weather_anomalies=False), weighted=False),
    ),
    Experiment("B_anomalies", "Weather relative to normal instead of raw", _lgbm(ANOMALIES, False)),
    Experiment("C_weighted", "B + area-weighted training", _lgbm(ANOMALIES, True)),
    Experiment(
        "D_no_climate", "C without El Nino / IOD", _lgbm(replace(ANOMALIES, climate=False), True)
    ),
    Experiment(
        "E_no_state", "C without state as an input", _lgbm(replace(ANOMALIES, state=False), True)
    ),
    Experiment(
        "F_strong_reg",
        "C with stronger regularisation",
        _lgbm(ANOMALIES, True, **STRONG_REGULARISATION),
    ),
    Experiment(
        "G_both_weather",
        "F with raw and relative weather",
        _lgbm(FeatureSet(), True, **STRONG_REGULARISATION),
    ),
]

# Round 2 builds on round 1's winner, D (relative weather, area-weighted, no El Nino inputs).
ROUND_2 = [
    ROUND_1[0],
    ROUND_1[1],
    ROUND_1[4],
    Experiment("H_no_state", "D without state as an input", _lgbm(NO_CLIMATE_NO_STATE, True)),
    Experiment(
        "I_per_crop", "D, but a separate model per crop", _lgbm(NO_CLIMATE, True, per_crop=True)
    ),
    Experiment(
        "J_per_crop_no_state",
        "I without state as an input",
        _lgbm(NO_CLIMATE_NO_STATE, True, per_crop=True),
    ),
    Experiment(
        "K_more_capacity",
        "D with bigger trees, more of them",
        _lgbm(NO_CLIMATE, True, **MORE_CAPACITY),
    ),
]

ROUNDS = {1: ROUND_1, 2: ROUND_2}
EXPERIMENTS = ROUND_2


def run_experiments(
    table: pd.DataFrame,
    test_years: list[int],
    experiments: list[Experiment] = EXPERIMENTS,
) -> pd.DataFrame:
    frames = []
    for exp in experiments:
        log.info("Experiment %s: %s", exp.name, exp.description)
        preds = rolling_predictions(table, exp.make, test_years)
        frames.append(preds.assign(model=exp.name))
    return metrics_table(pd.concat(frames, ignore_index=True))


def summary(metrics: pd.DataFrame, experiments: list[Experiment] = EXPERIMENTS) -> pd.DataFrame:
    """One row per experiment: overall skill, area-weighted skill, per-crop skill."""
    order = [e.name for e in experiments]
    desc = {e.name: e.description for e in experiments}
    overall = metrics[metrics["crop"] == "all"].set_index("model")
    per_crop = metrics[metrics["crop"] != "all"].pivot(
        index="model", columns="crop", values="skill_vs_trend"
    )
    out = pd.DataFrame(
        {
            "description": pd.Series(desc),
            "rmse_t_ha": overall["rmse_t_ha"],
            "skill": overall["skill_vs_trend"],
            "var_explained": overall["var_explained"],
            "skill_area_w": overall["skill_area_w"],
        }
    ).join(per_crop.add_prefix("skill_"))
    return out.reindex(order)


def to_markdown(table: pd.DataFrame, test_years: list[int], rain_source: str = "") -> str:
    cols = list(table.columns)
    rain = f", rainfall: {rain_source.upper()}" if rain_source else ""
    lines = [
        f"## Experiments: test years {test_years[0]}-{test_years[-1]}{rain}",
        "",
        "Skill = 1 - RMSE / RMSE of the trend baseline (higher is better; 0 = no better "
        "than trend). `var_explained` = 1 - (RMSE / RMSE_trend)^2: the share of the "
        "year-to-year variation the trend misses that the model explains. "
        "`skill_area_w` weights districts by crop area.",
        "",
        "| experiment | " + " | ".join(cols) + " |",
        "|---|" + "---|" * len(cols),
    ]
    for name, row in table.iterrows():
        cells = [f"{v:.3f}" if isinstance(v, float) else str(v) for v in row]
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def run(n_test_years: int = 8, reports_dir: Path | None = None, round_: int = 2) -> pd.DataFrame:
    from krishicast.config import get_settings
    from krishicast.ml.train import REPORTS_DIR, default_test_years

    reports_dir = reports_dir or REPORTS_DIR
    table = pd.read_parquet(get_settings().processed_dir / "features.parquet")
    test_years = default_test_years(table, n_test_years)
    experiments = ROUNDS[round_]
    rain = str(table["rain_source"].iloc[0]) if "rain_source" in table else "power"
    metrics = run_experiments(table, test_years, experiments)
    result = summary(metrics, experiments)
    reports_dir.mkdir(parents=True, exist_ok=True)
    stem = f"experiments_round{round_}_{rain}"
    metrics.to_csv(reports_dir / f"{stem}_detail.csv", index=False)
    (reports_dir / f"{stem}.md").write_text(to_markdown(result, test_years, rain))
    return result

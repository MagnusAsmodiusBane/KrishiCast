"""Run the evaluation, write a report, and fit the final model on all data.

Outputs (in ``reports/`` and ``models/`` at the project root):

* ``reports/metrics.csv`` and ``reports/metrics.md`` - model x crop scores
* ``reports/predictions.parquet`` - every out-of-sample prediction
* ``reports/feature_importance.csv`` - what the final model relies on
* ``models/lightgbm.txt`` + ``models/lightgbm.json`` - the trained model and its
  metadata (features, categories, training years, evaluation scores)
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from krishicast import __version__
from krishicast.config import PROJECT_ROOT, get_settings
from krishicast.ml.evaluate import evaluable, metrics_table, rolling_predictions
from krishicast.ml.models import MODELS, LightGBMModel, default_model

log = logging.getLogger(__name__)

REPORTS_DIR = PROJECT_ROOT / "reports"
MODELS_DIR = PROJECT_ROOT / "models"


def default_test_years(table: pd.DataFrame, n: int) -> list[int]:
    years = sorted(evaluable(table)["year"].unique())
    return [int(y) for y in years[-n:]]


def evaluate_models(
    table: pd.DataFrame,
    test_years: list[int],
    model_names: list[str],
    spatial: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    frames = []
    for name in model_names:
        preds = rolling_predictions(table, MODELS[name], test_years, spatial=spatial)
        frames.append(preds.assign(model=name))
    predictions = pd.concat(frames, ignore_index=True)
    return predictions, metrics_table(predictions)


def to_markdown(metrics: pd.DataFrame, title: str) -> str:
    cols = [
        "crop",
        "model",
        "n",
        "rmse_t_ha",
        "mae_t_ha",
        "mape_pct",
        "r2",
        "skill_vs_trend",
        "skill_area_w",
    ]
    lines = [f"## {title}", "", "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for row in metrics[cols].itertuples(index=False):
        cells = [f"{v:.3f}" if isinstance(v, float) else str(v) for v in row]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def run(
    n_test_years: int = 8,
    spatial: bool = False,
    model_names: list[str] | None = None,
    reports_dir: Path = REPORTS_DIR,
    models_dir: Path = MODELS_DIR,
) -> pd.DataFrame:
    settings = get_settings()
    table = pd.read_parquet(settings.processed_dir / "features.parquet")
    model_names = model_names or list(MODELS)
    test_years = default_test_years(table, n_test_years)
    log.info("Test years: %s (each predicted by a model trained on earlier years)", test_years)

    predictions, metrics = evaluate_models(table, test_years, model_names, spatial=spatial)
    reports_dir.mkdir(parents=True, exist_ok=True)
    suffix = "_unseen_districts" if spatial else ""
    title = "Unseen districts and future years" if spatial else "Future years"
    predictions.to_parquet(reports_dir / f"predictions{suffix}.parquet", index=False)
    metrics.to_csv(reports_dir / f"metrics{suffix}.csv", index=False)
    (reports_dir / f"metrics{suffix}.md").write_text(
        to_markdown(metrics, f"{title}: test years {test_years[0]}-{test_years[-1]}")
    )

    if "lightgbm" in model_names and not spatial:
        final = default_model().fit(evaluable(table))
        final.importance().to_csv(reports_dir / "feature_importance.csv", index=False)
        save_model(final, table, metrics, test_years, models_dir)
    return metrics


def save_model(model: LightGBMModel, table, metrics, test_years, models_dir: Path) -> None:
    models_dir.mkdir(parents=True, exist_ok=True)
    model.model_.booster_.save_model(str(models_dir / "lightgbm.txt"))
    overall = metrics[(metrics["model"] == "lightgbm") & (metrics["crop"] == "all")]
    meta = {
        "version": __version__,
        "rain_source": str(table["rain_source"].iloc[0]) if "rain_source" in table else "power",
        "history_lag": int(table["history_lag"].iloc[0]) if "history_lag" in table else 1,
        "area_weighted": model.area_weighted,
        "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "target": "relative anomaly (yield - trend) / trend",
        "features": model.features_,
        "categories": model.categories_,
        "params": model.params,
        "training_years": [int(table["year"].min()), int(table["year"].max())],
        "training_rows": int(len(evaluable(table))),
        "evaluation": {
            "test_years": test_years,
            "overall": overall.drop(columns=["model", "crop"]).to_dict("records")[0]
            if len(overall)
            else None,
        },
    }
    (models_dir / "lightgbm.json").write_text(json.dumps(meta, indent=2, default=str))
    log.info("Saved model to %s", models_dir / "lightgbm.txt")

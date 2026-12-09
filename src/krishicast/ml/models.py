"""Forecast models. Every model predicts ``yield_t_ha`` for rows of the feature table.

* ``LastYear`` and ``Trend`` are baselines: any real model has to beat them.
* ``LightGBMModel`` learns how this season's conditions move yield away from the
  district's own trend. It predicts the *relative* anomaly
  ``(yield - trend) / trend`` so one model can serve crops whose yields differ by
  10x (cotton lint ~0.4 t/ha, rice ~3 t/ha).

Only features known before or during the season are allowed in; current-year
area and production are excluded by construction (``feature_columns``).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

STAGES = ("sowing", "vegetative", "flowering", "grain_fill", "season")
CLIMATE_PREFIXES = ("nino34_", "dmi_")
HISTORY = ("yield_lag1", "yield_mean5", "trend_pred", "area_lag1_log")
SOIL = ("clay_pct", "sand_pct", "silt_pct", "soc_g_kg", "ph", "cec_cmol_kg", "nitrogen_g_kg")
LOCATION = ("lat", "lon")
CATEGORICAL = ("crop", "state")
MIN_TREND = 0.05


@dataclass(frozen=True)
class FeatureSet:
    """Which groups of inputs a model may use (for experiments and ablations)."""

    raw_weather: bool = True  # stage weather as raw amounts
    weather_anomalies: bool = True  # stage weather relative to the district's normal
    climate: bool = True  # El Nino / IOD indices
    state: bool = True  # state as a categorical input


ALL_FEATURES = FeatureSet()


def _is_stage(c: str) -> bool:
    return c.startswith(tuple(f"{s}_" for s in STAGES))


def _is_anomaly(c: str) -> bool:
    return _is_stage(c) and c.endswith(("_pct", "_anom"))


def feature_columns(table: pd.DataFrame, features: FeatureSet = ALL_FEATURES) -> list[str]:
    """An allow-list of model inputs. Anything not listed (current-year area or
    production, the target itself) can never leak in, even if added to the table."""
    cols = []
    for c in table.columns:
        if _is_anomaly(c):
            keep = features.weather_anomalies
        elif _is_stage(c):
            keep = features.raw_weather
        elif c.startswith(CLIMATE_PREFIXES):
            keep = features.climate
        else:
            keep = c in HISTORY or c in SOIL or c in LOCATION
        if keep:
            cols.append(c)
    cats = [c for c in CATEGORICAL if c in table.columns and (c != "state" or features.state)]
    return cols + cats


class LastYear:
    name = "last_year"

    def fit(self, train: pd.DataFrame) -> LastYear:
        return self

    def predict(self, rows: pd.DataFrame) -> np.ndarray:
        return rows["yield_lag1"].fillna(rows["yield_mean5"]).fillna(rows["trend_pred"]).to_numpy()


class Trend:
    name = "trend"

    def fit(self, train: pd.DataFrame) -> Trend:
        return self

    def predict(self, rows: pd.DataFrame) -> np.ndarray:
        return rows["trend_pred"].fillna(rows["yield_mean5"]).to_numpy()


@dataclass
class LightGBMModel:
    name: str = "lightgbm"
    params: dict = field(
        default_factory=lambda: {
            "objective": "huber",
            "alpha": 0.15,  # huber threshold on the relative anomaly (15 %)
            "n_estimators": 700,
            "learning_rate": 0.03,
            "num_leaves": 31,
            "min_child_samples": 40,
            "subsample": 0.8,
            "subsample_freq": 1,
            "colsample_bytree": 0.8,
            "reg_lambda": 1.0,
            "verbose": -1,
        }
    )
    seed: int = 42
    features: FeatureSet = ALL_FEATURES
    # Weight each training row by sqrt(last year's area): big producing districts
    # count more, but small ones are not ignored. Weights never enter predictions.
    area_weighted: bool = False
    features_: list[str] = field(default_factory=list)
    categories_: dict[str, list] = field(default_factory=dict)
    model_: object = None

    def _matrix(self, rows: pd.DataFrame) -> pd.DataFrame:
        X = rows[self.features_].copy()
        for c, cats in self.categories_.items():
            # Fixed category lists so codes match between training and prediction;
            # a state never seen in training becomes missing, not a wrong code.
            X[c] = pd.Categorical(X[c].where(X[c].isin(cats)), categories=cats)
        return X

    def fit(self, train: pd.DataFrame) -> LightGBMModel:
        import lightgbm as lgb

        train = train[train["trend_pred"].notna()]
        self.features_ = feature_columns(train, self.features)
        self.categories_ = {
            c: sorted(train[c].dropna().unique()) for c in CATEGORICAL if c in self.features_
        }
        target = (train["yield_t_ha"] - train["trend_pred"]) / train["trend_pred"].clip(
            lower=MIN_TREND
        )
        weights = None
        if self.area_weighted:
            area = np.expm1(train["area_lag1_log"])
            weights = np.sqrt(area.fillna(area.median()).clip(lower=1)).to_numpy()
        self.model_ = lgb.LGBMRegressor(random_state=self.seed, **self.params)
        self.model_.fit(self._matrix(train), target.clip(-1, 2), sample_weight=weights)
        return self

    def predict(self, rows: pd.DataFrame) -> np.ndarray:
        rel = self.model_.predict(self._matrix(rows))
        return (rows["trend_pred"].clip(lower=MIN_TREND) * (1 + rel)).to_numpy()

    def contributions(self, rows: pd.DataFrame) -> pd.DataFrame:
        """Per-feature contributions (TreeSHAP) in t/ha; see ``krishicast.ml.explain``."""
        return _contributions(self.model_.booster_, self._matrix(rows), rows, self.features_)

    def importance(self, top: int = 20) -> pd.DataFrame:
        booster = self.model_.booster_
        gain = booster.feature_importance(importance_type="gain")
        df = pd.DataFrame({"feature": booster.feature_name(), "gain": gain})
        df["share"] = df["gain"] / df["gain"].sum()
        return df.sort_values("gain", ascending=False).head(top).reset_index(drop=True)


def _contributions(booster, X: pd.DataFrame, rows: pd.DataFrame, features: list[str]):
    """TreeSHAP contributions from LightGBM (``pred_contrib``), converted from the
    relative-anomaly scale to t/ha. Columns: one per feature plus ``base``; each row
    sums to (prediction - trend)."""
    raw = booster.predict(X, pred_contrib=True)
    trend = rows["trend_pred"].clip(lower=MIN_TREND).to_numpy()[:, None]
    out = pd.DataFrame(raw * trend, columns=[*features, "base"], index=rows.index)
    return out


@dataclass
class SavedLightGBM:
    """A trained model loaded from ``models/`` (what the API will serve)."""

    booster: object
    features_: list[str]
    categories_: dict[str, list]
    meta: dict

    @classmethod
    def load(cls, models_dir) -> SavedLightGBM:
        import json
        from pathlib import Path

        import lightgbm as lgb

        models_dir = Path(models_dir)
        meta = json.loads((models_dir / "lightgbm.json").read_text())
        booster = lgb.Booster(model_file=str(models_dir / "lightgbm.txt"))
        return cls(booster, meta["features"], meta.get("categories", {}), meta)

    def _matrix(self, rows: pd.DataFrame) -> pd.DataFrame:
        X = rows[self.features_].copy()
        for c, cats in self.categories_.items():
            X[c] = pd.Categorical(X[c].where(X[c].isin(cats)), categories=cats)
        return X

    def predict(self, rows: pd.DataFrame) -> np.ndarray:
        rel = self.booster.predict(self._matrix(rows))
        return (rows["trend_pred"].clip(lower=MIN_TREND) * (1 + rel)).to_numpy()

    def contributions(self, rows: pd.DataFrame) -> pd.DataFrame:
        return _contributions(self.booster, self._matrix(rows), rows, self.features_)


@dataclass
class PerCropModel:
    """A separate LightGBM model for each crop, built from one template."""

    template: LightGBMModel = field(default_factory=LightGBMModel)
    name: str = "lightgbm_per_crop"
    models_: dict[str, LightGBMModel] = field(default_factory=dict)

    def fit(self, train: pd.DataFrame) -> PerCropModel:
        for crop, rows in train.groupby("crop"):
            model = replace(self.template, features_=[], categories_={}, model_=None)
            self.models_[crop] = model.fit(rows)
        return self

    def predict(self, rows: pd.DataFrame) -> np.ndarray:
        out = rows["trend_pred"].to_numpy(dtype=float).copy()  # unseen crop -> trend
        for crop, idx in rows.groupby("crop").indices.items():
            if crop in self.models_:
                out[idx] = self.models_[crop].predict(rows.iloc[idx])
        return out


# The default model, chosen by the experiments (reports/experiments_round2_imd.md):
# weather relative to each district's normal, area-weighted training, more capacity,
# and no El Nino/IOD or state inputs - both let the model memorise particular years
# and regions instead of learning how weather affects crops.
DEFAULT_FEATURES = FeatureSet(raw_weather=False, climate=False, state=False)
DEFAULT_PARAMS_OVERRIDE = {
    "num_leaves": 63,
    "min_child_samples": 20,
    "n_estimators": 1200,
    "learning_rate": 0.02,
}


def default_model() -> LightGBMModel:
    model = LightGBMModel(features=DEFAULT_FEATURES, area_weighted=True)
    model.params = {**model.params, **DEFAULT_PARAMS_OVERRIDE}
    return model


MODELS = {"last_year": LastYear, "trend": Trend, "lightgbm": default_model}

"""Chronological splitting and lightweight Random Forest model training."""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from src.features import (
    CATEGORICAL_FEATURES,
    FEATURE_COLUMNS,
    NUMERIC_FEATURES,
    TARGET_COLUMN,
)


@dataclass(frozen=True)
class ChronologicalSplits:
    train: pd.DataFrame
    validation: pd.DataFrame
    test: pd.DataFrame


def split_chronologically(
    features: pd.DataFrame,
    train_fraction: float = 0.70,
    validation_fraction: float = 0.15,
) -> ChronologicalSplits:
    """Split at unique date boundaries, preserving all series on each date."""
    if not 0 < train_fraction < 1:
        raise ValueError("train_fraction must be between 0 and 1")
    if not 0 < validation_fraction < 1:
        raise ValueError("validation_fraction must be between 0 and 1")
    if train_fraction + validation_fraction >= 1:
        raise ValueError("train_fraction plus validation_fraction must be below 1")
    required = {"Date", TARGET_COLUMN, *FEATURE_COLUMNS}
    missing = sorted(required.difference(features.columns))
    if missing:
        raise ValueError("Feature dataset is missing columns: " + ", ".join(missing))

    frame = features.copy()
    frame["Date"] = pd.to_datetime(frame["Date"], errors="coerce")
    if frame["Date"].isna().any():
        raise ValueError("Feature dataset contains invalid dates")
    frame = frame.sort_values(
        ["Date", "Store_ID", "Product_ID"], ignore_index=True
    )
    dates = pd.DatetimeIndex(frame["Date"].drop_duplicates().sort_values())
    if len(dates) < 3:
        raise ValueError("At least three distinct feature dates are required to split")

    train_stop = max(1, int(len(dates) * train_fraction))
    validation_stop = max(
        train_stop + 1,
        int(len(dates) * (train_fraction + validation_fraction)),
    )
    if validation_stop >= len(dates):
        raise ValueError("Date range is too short for the requested split fractions")
    train_dates = dates[:train_stop]
    validation_dates = dates[train_stop:validation_stop]
    test_dates = dates[validation_stop:]

    train = frame.loc[frame["Date"].isin(train_dates)].copy()
    validation = frame.loc[frame["Date"].isin(validation_dates)].copy()
    test = frame.loc[frame["Date"].isin(test_dates)].copy()
    if min(len(train), len(validation), len(test)) == 0:
        raise ValueError("Chronological split produced an empty partition")
    return ChronologicalSplits(train=train, validation=validation, test=test)


def create_random_forest_pipeline(
    n_estimators: int = 50,
    max_depth: int = 14,
    min_samples_leaf: int = 2,
    n_jobs: int = 2,
    random_state: int = 42,
) -> Pipeline:
    """Build a reproducible RF model with train-fitted categorical encoding."""
    preprocessing = ColumnTransformer(
        transformers=[
            (
                "categorical",
                OneHotEncoder(handle_unknown="ignore"),
                list(CATEGORICAL_FEATURES),
            ),
            ("numeric", "passthrough", list(NUMERIC_FEATURES)),
        ],
        remainder="drop",
        verbose_feature_names_out=False,
    )
    regressor = RandomForestRegressor(
        n_estimators=n_estimators,
        max_depth=max_depth,
        min_samples_leaf=min_samples_leaf,
        n_jobs=n_jobs,
        random_state=random_state,
    )
    return Pipeline(
        [("preprocessor", preprocessing), ("regressor", regressor)]
    )


def train_model(
    training_data: pd.DataFrame,
    n_estimators: int = 50,
    max_depth: int = 14,
    min_samples_leaf: int = 2,
    n_jobs: int = 2,
    random_state: int = 42,
) -> tuple[Pipeline, float]:
    """Fit one Random Forest on the chronological training partition."""
    if training_data.empty:
        raise ValueError("Cannot train on an empty dataset")
    model = create_random_forest_pipeline(
        n_estimators=n_estimators,
        max_depth=max_depth,
        min_samples_leaf=min_samples_leaf,
        n_jobs=n_jobs,
        random_state=random_state,
    )
    x_train = training_data.loc[:, FEATURE_COLUMNS]
    y_train = pd.to_numeric(training_data[TARGET_COLUMN], errors="coerce")
    if y_train.isna().any() or y_train.lt(0).any():
        raise ValueError("Training target must contain non-negative numeric demand")
    started = time.perf_counter()
    model.fit(x_train, y_train)
    duration_seconds = time.perf_counter() - started
    return model, duration_seconds


def save_model(
    model: Pipeline,
    artifact_path: str | Path,
    metadata: dict[str, Any],
) -> Path:
    """Persist the estimator, fitted preprocessing, schema, and metadata."""
    destination = Path(artifact_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    artifact = {
        "model": model,
        "feature_columns": list(FEATURE_COLUMNS),
        "categorical_features": list(CATEGORICAL_FEATURES),
        "numeric_features": list(NUMERIC_FEATURES),
        "target_column": TARGET_COLUMN,
        "metadata": metadata,
    }
    joblib.dump(artifact, destination)
    return destination


def load_model(artifact_path: str | Path) -> dict[str, Any]:
    """Load a trusted RetailIQ artifact and validate its inference schema."""
    source = Path(artifact_path)
    if not source.is_file():
        raise FileNotFoundError(f"Trained model artifact does not exist: {source}")
    artifact = joblib.load(source)
    if not isinstance(artifact, dict) or "model" not in artifact:
        raise ValueError("Model artifact has an invalid format")
    if artifact.get("feature_columns") != list(FEATURE_COLUMNS):
        raise ValueError("Model artifact feature schema does not match this code")
    if not hasattr(artifact["model"], "predict"):
        raise ValueError("Model artifact does not contain a prediction pipeline")
    return artifact

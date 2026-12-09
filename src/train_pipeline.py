"""Train, recursively evaluate, and persist the RetailIQ demand model."""

from __future__ import annotations

import argparse
import json
import platform
from pathlib import Path
from typing import Any

import pandas as pd
import sklearn

from src.features import (
    CATEGORICAL_FEATURES,
    FEATURE_COLUMNS,
    LAG_FEATURES,
    NUMERIC_FEATURES,
    ROLLING_MEAN_FEATURES,
    ROLLING_STD_FEATURES,
    TARGET_COLUMN,
)
from src.forecasting import forecast_demand
from src.model_evaluation import (
    evaluate_holdout,
    feature_importance_frame,
    save_evaluation_charts,
)
from src.model_training import (
    load_model,
    save_model,
    split_chronologically,
    train_model,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def run_training_pipeline(
    feature_path: str | Path | None = None,
    daily_path: str | Path | None = None,
    model_path: str | Path | None = None,
    reports_dir: str | Path | None = None,
    forecast_dir: str | Path | None = None,
    n_estimators: int = 50,
    max_depth: int = 14,
    n_jobs: int = 2,
) -> dict[str, Any]:
    """Run one chronological training fit, holdout evaluation, and sample forecast."""
    feature_file = Path(feature_path) if feature_path else (
        PROJECT_ROOT / "data" / "processed" / "retail_sales_features.csv"
    )
    daily_file = Path(daily_path) if daily_path else (
        PROJECT_ROOT / "data" / "processed" / "retail_sales_daily.csv"
    )
    artifact_file = Path(model_path) if model_path else (
        PROJECT_ROOT / "models" / "retail_rf_pipeline.joblib"
    )
    report_path = Path(reports_dir) if reports_dir else PROJECT_ROOT / "reports"
    forecast_path = Path(forecast_dir) if forecast_dir else (
        PROJECT_ROOT / "data" / "processed" / "forecasts"
    )
    for path in (feature_file, daily_file):
        if not path.is_file():
            raise FileNotFoundError(
                f"Required input not found: {path}. Run `python -m src.features` first."
            )

    features = pd.read_csv(feature_file, parse_dates=["Date"])
    daily = pd.read_csv(daily_file, parse_dates=["Date"])
    splits = split_chronologically(features)
    model, training_duration = train_model(
        splits.train,
        n_estimators=n_estimators,
        max_depth=max_depth,
        n_jobs=n_jobs,
    )

    split_summary = {
        "train": _partition_summary(splits.train),
        "validation": _partition_summary(splits.validation),
        "test": _partition_summary(splits.test),
    }
    schema = {
        "feature_columns": list(FEATURE_COLUMNS),
        "categorical_features": list(CATEGORICAL_FEATURES),
        "numeric_features": list(NUMERIC_FEATURES),
        "target_column": TARGET_COLUMN,
        "calendar_features": [
            "day_of_week",
            "day_of_month",
            "month",
            "quarter",
            "day_of_year",
            "is_weekend",
        ],
        "lag_features": list(LAG_FEATURES),
        "rolling_mean_features": list(ROLLING_MEAN_FEATURES),
        "rolling_std_features": list(ROLLING_STD_FEATURES),
        "promotion_feature": {
            "name": "Promotion",
            "inference_default": False,
            "assumption": "No future promotions unless explicitly passed to the forecaster.",
        },
        "missing_calendar_dates": "Inserted per product-store and assigned zero Units_Sold.",
        "warmup_rows": "Rows without 28 prior days are dropped from the feature dataset.",
    }
    metadata = {
        "model_type": "RandomForestRegressor",
        "random_state": 42,
        "n_estimators": n_estimators,
        "max_depth": max_depth,
        "min_samples_leaf": 2,
        "n_jobs": n_jobs,
        "training_duration_seconds": training_duration,
        "python_version": platform.python_version(),
        "scikit_learn_version": sklearn.__version__,
        "feature_rows": int(len(features)),
        "splits": split_summary,
        "feature_schema": schema,
    }
    artifact_file.parent.mkdir(parents=True, exist_ok=True)
    saved_artifact = save_model(model, artifact_file, metadata)
    loaded = load_model(saved_artifact)
    fitted_model = loaded["model"]

    report_path.mkdir(parents=True, exist_ok=True)
    metadata_file = artifact_file.parent / "model_metadata.json"
    metadata_file.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    schema_file = artifact_file.parent / "feature_schema.json"
    schema_file.write_text(json.dumps(schema, indent=2), encoding="utf-8")

    validation_metrics, validation_predictions = evaluate_holdout(
        fitted_model, daily, splits.validation
    )
    test_metrics, test_predictions = evaluate_holdout(
        fitted_model, daily, splits.test
    )
    test_predictions_path = report_path / "test_predictions.csv"
    test_predictions.to_csv(test_predictions_path, index=False, date_format="%Y-%m-%d")

    pairs = (
        daily.loc[:, ["Store_ID", "Product_ID"]]
        .drop_duplicates()
        .sort_values(["Store_ID", "Product_ID"])
    )
    sample_store = str(pairs.iloc[0]["Store_ID"])
    sample_product = str(pairs.iloc[0]["Product_ID"])
    forecast_start = daily["Date"].max().normalize() + pd.Timedelta(1, unit="D")
    forecast_path.mkdir(parents=True, exist_ok=True)
    sample_forecasts: dict[int, pd.DataFrame] = {}
    for horizon in (7, 14, 30):
        forecast = forecast_demand(
            fitted_model,
            daily,
            product_id=sample_product,
            store_id=sample_store,
            horizon=horizon,
            start_date=forecast_start,
        )
        sample_forecasts[horizon] = forecast
        forecast_file = forecast_path / (
            f"forecast_{sample_product}_{sample_store}_{horizon}_day.csv"
        )
        forecast.to_csv(forecast_file, index=False, date_format="%Y-%m-%d")

    importance = feature_importance_frame(fitted_model)
    importance_path = report_path / "feature_importance.csv"
    importance.to_csv(importance_path, index=False)
    charts = save_evaluation_charts(
        test_predictions,
        test_metrics,
        fitted_model,
        sample_forecasts[30],
        report_path / "figures",
    )
    metrics = {
        "model_type": "RandomForestRegressor",
        "data_source": "data/processed/retail_sales_daily.csv",
        "evaluation_strategy": (
            "Chronological 70/15/15 split by date. Validation and test predictions "
            "are recursive; actual demand within each holdout is not fed back."
        ),
        "future_promotion_assumption": (
            "Future Promotion defaults to false. Holdout promotions are not used "
            "when generating predictions."
        ),
        "mape_definition": (
            "Mean absolute percentage error over non-zero actual observations; "
            "null if every actual is zero."
        ),
        "split_sizes": split_summary,
        "training_duration_seconds": training_duration,
        "validation": validation_metrics,
        "test": test_metrics,
        "sample_forecast": {
            "store_id": sample_store,
            "product_id": sample_product,
            "start_date": forecast_start.strftime("%Y-%m-%d"),
            "horizons_days": [7, 14, 30],
            "assumed_future_promotion": False,
        },
        "artifacts": {
            "model": str(saved_artifact),
            "feature_schema": str(schema_file),
            "metadata": str(metadata_file),
            "test_predictions": str(test_predictions_path),
            "feature_importance": str(importance_path),
            "charts": {name: str(path) for name, path in charts.items()},
        },
    }
    metrics_path = report_path / "model_metrics.json"
    metrics_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return {
        "model": fitted_model,
        "metadata": metadata,
        "metrics": metrics,
        "metrics_path": metrics_path,
        "artifact_path": saved_artifact,
        "sample_forecasts": sample_forecasts,
        "validation_predictions": validation_predictions,
        "test_predictions": test_predictions,
        "charts": charts,
    }


def _partition_summary(partition: pd.DataFrame) -> dict[str, Any]:
    dates = pd.to_datetime(partition["Date"])
    return {
        "rows": int(len(partition)),
        "unique_dates": int(dates.nunique()),
        "start_date": dates.min().strftime("%Y-%m-%d"),
        "end_date": dates.max().strftime("%Y-%m-%d"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feature-data", type=Path)
    parser.add_argument("--daily-data", type=Path)
    parser.add_argument("--model-out", type=Path)
    parser.add_argument("--reports-dir", type=Path)
    parser.add_argument("--forecast-dir", type=Path)
    parser.add_argument("--trees", type=int, default=50)
    parser.add_argument("--max-depth", type=int, default=14)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    result = run_training_pipeline(
        feature_path=args.feature_data,
        daily_path=args.daily_data,
        model_path=args.model_out,
        reports_dir=args.reports_dir,
        forecast_dir=args.forecast_dir,
        n_estimators=args.trees,
        max_depth=args.max_depth,
        n_jobs=args.jobs,
    )
    metrics = result["metrics"]
    print(f"Model: {result['artifact_path']}")
    print(f"Training duration: {metrics['training_duration_seconds']:.2f} seconds")
    for split_name in ("train", "validation", "test"):
        print(
            f"{split_name.title()} rows: "
            f"{metrics['split_sizes'][split_name]['rows']:,}"
        )
    print(f"Test metrics: {json.dumps(metrics['test'], sort_keys=True)}")
    print(f"Metrics report: {result['metrics_path']}")
    print(f"Sample forecasts: {metrics['sample_forecast']}")


if __name__ == "__main__":
    main()

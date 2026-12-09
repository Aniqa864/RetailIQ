"""Zero-safe demand metrics, recursive holdout evaluation, and charts."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

from src.forecasting import recursive_forecast, seasonal_naive_forecast


def calculate_metrics(actual: np.ndarray, predicted: np.ndarray) -> dict[str, float | None]:
    """Calculate regression metrics; MAPE excludes zero-demand observations."""
    y_true = np.asarray(actual, dtype=float).reshape(-1)
    y_pred = np.asarray(predicted, dtype=float).reshape(-1)
    if y_true.size == 0 or y_true.size != y_pred.size:
        raise ValueError("actual and predicted must be non-empty arrays of equal length")
    if not np.isfinite(y_true).all() or not np.isfinite(y_pred).all():
        raise ValueError("Metric inputs must contain finite values")

    errors = y_true - y_pred
    nonzero_actual = y_true != 0
    mape = (
        float(np.mean(np.abs(errors[nonzero_actual] / y_true[nonzero_actual])) * 100)
        if nonzero_actual.any()
        else None
    )
    absolute_actual = float(np.abs(y_true).sum())
    absolute_error = float(np.abs(errors).sum())
    wape = (
        absolute_error / absolute_actual * 100
        if absolute_actual > 0
        else (0.0 if absolute_error == 0 else None)
    )
    return {
        "MAE": float(mean_absolute_error(y_true, y_pred)),
        "RMSE": float(np.sqrt(mean_squared_error(y_true, y_pred))),
        "MAPE_percent": mape,
        "WAPE_percent": float(wape) if wape is not None else None,
        "R2": float(r2_score(y_true, y_pred)) if y_true.size >= 2 else None,
    }


def evaluate_holdout(
    model: Any,
    historical_data: pd.DataFrame,
    target_data: pd.DataFrame,
) -> tuple[dict[str, dict[str, float | None]], pd.DataFrame]:
    """Evaluate recursive forecasts using only history before the holdout starts."""
    if target_data.empty:
        raise ValueError("Cannot evaluate an empty holdout period")
    required = {"Date", "Store_ID", "Product_ID", "Units_Sold"}
    missing = sorted(required.difference(target_data.columns))
    if missing:
        raise ValueError("Holdout data is missing columns: " + ", ".join(missing))

    target = target_data.loc[
        :, ["Date", "Store_ID", "Product_ID", "Units_Sold"]
    ].copy()
    target["Date"] = pd.to_datetime(target["Date"], errors="coerce")
    if target["Date"].isna().any():
        raise ValueError("Holdout data contains invalid dates")
    target = target.sort_values(
        ["Date", "Store_ID", "Product_ID"], ignore_index=True
    )
    start_date = target["Date"].min()
    horizon = int(target["Date"].nunique())

    forest_forecast = recursive_forecast(
        model=model,
        history=historical_data,
        horizon=horizon,
        start_date=start_date,
    )
    baseline_forecast = seasonal_naive_forecast(
        history=historical_data,
        horizon=horizon,
        start_date=start_date,
    )
    predictions = target.merge(
        forest_forecast,
        on=["Date", "Store_ID", "Product_ID"],
        validate="one_to_one",
    ).rename(columns={"Forecast_Units": "Random_Forest"})
    predictions = predictions.drop(columns=["Promotion"])
    predictions = predictions.merge(
        baseline_forecast.loc[
            :, ["Date", "Store_ID", "Product_ID", "Forecast_Units"]
        ].rename(columns={"Forecast_Units": "Seasonal_Naive"}),
        on=["Date", "Store_ID", "Product_ID"],
        validate="one_to_one",
    )
    if len(predictions) != len(target):
        raise ValueError("Recursive forecasts did not cover every holdout row")

    actual = predictions["Units_Sold"].to_numpy(dtype=float)
    metrics = {
        "random_forest": calculate_metrics(
            actual, predictions["Random_Forest"].to_numpy(dtype=float)
        ),
        "seasonal_naive": calculate_metrics(
            actual, predictions["Seasonal_Naive"].to_numpy(dtype=float)
        ),
    }
    return metrics, predictions


def feature_importance_frame(model: Any) -> pd.DataFrame:
    """Return fitted transformed-feature importances in descending order."""
    preprocessor = model.named_steps["preprocessor"]
    estimator = model.named_steps["regressor"]
    names = preprocessor.get_feature_names_out()
    importance = pd.DataFrame(
        {"Feature": names, "Importance": estimator.feature_importances_}
    )
    return importance.sort_values("Importance", ascending=False, ignore_index=True)


def save_evaluation_charts(
    test_predictions: pd.DataFrame,
    test_metrics: dict[str, dict[str, float | None]],
    model: Any,
    forecast_30_day: pd.DataFrame,
    output_dir: str | Path,
) -> dict[str, Path]:
    """Persist the five requested model and forecast evaluation charts."""
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}

    daily = (
        test_predictions.groupby("Date", as_index=False)
        .agg(
            Actual=("Units_Sold", "sum"),
            Random_Forest=("Random_Forest", "sum"),
            Seasonal_Naive=("Seasonal_Naive", "sum"),
        )
        .sort_values("Date")
    )
    fig, axis = plt.subplots(figsize=(12, 5))
    axis.plot(daily["Date"], daily["Actual"], label="Actual", color="#243b53")
    axis.plot(
        daily["Date"],
        daily["Random_Forest"],
        label="Random Forest",
        color="#087e8b",
    )
    axis.set(title="Held-out Daily Demand: Actual vs Random Forest", ylabel="Units")
    axis.legend()
    fig.autofmt_xdate()
    fig.tight_layout()
    paths["actual_vs_predicted"] = destination / "model_actual_vs_predicted.png"
    _save_figure(fig, paths["actual_vs_predicted"])

    fig, axes = plt.subplots(2, 2, figsize=(10, 8))
    metric_names = ("MAE", "RMSE", "MAPE_percent", "WAPE_percent")
    for axis, metric in zip(axes.flat, metric_names):
        labels = ("Random Forest", "Seasonal naive")
        values = [
            test_metrics["random_forest"].get(metric),
            test_metrics["seasonal_naive"].get(metric),
        ]
        plotted = [np.nan if value is None else value for value in values]
        axis.bar(labels, plotted, color=["#087e8b", "#829ab1"])
        axis.set_title(metric.replace("_percent", " (%)"))
        axis.tick_params(axis="x", rotation=12)
    fig.suptitle("Recursive Test Metrics: Random Forest vs Seasonal Naive")
    fig.tight_layout()
    paths["baseline_comparison"] = destination / "model_baseline_comparison.png"
    _save_figure(fig, paths["baseline_comparison"])

    importance = feature_importance_frame(model).head(20).sort_values("Importance")
    fig, axis = plt.subplots(figsize=(10, 7))
    axis.barh(importance["Feature"], importance["Importance"], color="#087e8b")
    axis.set(title="Random Forest Feature Importance", xlabel="Importance")
    fig.tight_layout()
    paths["feature_importance"] = destination / "model_feature_importance.png"
    _save_figure(fig, paths["feature_importance"])

    residuals = (
        test_predictions["Units_Sold"] - test_predictions["Random_Forest"]
    )
    fig, axis = plt.subplots(figsize=(9, 5))
    axis.hist(residuals, bins=35, color="#2f5061", edgecolor="white")
    axis.axvline(0, color="#c05640", linestyle="--")
    axis.set(
        title="Random Forest Test Residual Distribution",
        xlabel="Actual minus predicted units",
        ylabel="Observations",
    )
    fig.tight_layout()
    paths["residual_distribution"] = destination / "model_residual_distribution.png"
    _save_figure(fig, paths["residual_distribution"])

    fig, axis = plt.subplots(figsize=(10, 5))
    axis.plot(
        forecast_30_day["Date"],
        forecast_30_day["Forecast_Units"],
        marker="o",
        color="#087e8b",
    )
    axis.set(
        title="Sample 30-Day Recursive Demand Forecast",
        xlabel="Forecast date",
        ylabel="Forecast units",
    )
    fig.autofmt_xdate()
    fig.tight_layout()
    paths["sample_forecast"] = destination / "sample_30_day_forecast.png"
    _save_figure(fig, paths["sample_forecast"])
    return paths


def _save_figure(figure: plt.Figure, path: Path) -> None:
    figure.savefig(path, dpi=140, bbox_inches="tight")
    plt.close(figure)

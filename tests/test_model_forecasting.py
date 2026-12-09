import numpy as np
import pandas as pd
import pytest

from src.features import FEATURE_COLUMNS, build_features
from src.forecasting import forecast_demand
from src.model_evaluation import calculate_metrics, evaluate_holdout
from src.model_training import load_model, save_model, split_chronologically, train_model


@pytest.fixture(scope="module")
def trained_bundle(tmp_path_factory):
    rows = []
    start = pd.Timestamp("2025-01-01")
    for offset in range(90):
        date = start + pd.Timedelta(offset, unit="D")
        for store_num in (1, 2):
            for product_num in (1, 2):
                rows.append(
                    {
                        "Date": date,
                        "Store_ID": f"S{store_num:03d}",
                        "Product_ID": f"P{product_num:03d}",
                        "Units_Sold": float(
                            8 + offset % 7 + store_num + product_num
                        ),
                        "Promotion": offset % 11 == 0,
                    }
                )
    daily = pd.DataFrame(rows)
    features = build_features(daily)
    splits = split_chronologically(features)
    model, _ = train_model(
        splits.train,
        n_estimators=8,
        max_depth=6,
        n_jobs=1,
        random_state=17,
    )
    artifact_path = tmp_path_factory.mktemp("model") / "model.joblib"
    save_model(model, artifact_path, {"source": "test fixture"})
    artifact = load_model(artifact_path)
    return daily, features, splits, artifact


def test_chronological_split_has_non_overlapping_date_ranges(trained_bundle):
    _, _, splits, _ = trained_bundle

    assert splits.train["Date"].max() < splits.validation["Date"].min()
    assert splits.validation["Date"].max() < splits.test["Date"].min()
    assert len(splits.train) + len(splits.validation) + len(splits.test) > 0


def test_saved_model_loads_and_uses_consistent_feature_schema(trained_bundle):
    _, features, _, artifact = trained_bundle
    inference_row = features.iloc[[0]].loc[:, FEATURE_COLUMNS]

    assert artifact["feature_columns"] == list(FEATURE_COLUMNS)
    assert artifact["metadata"]["source"] == "test fixture"
    assert artifact["model"].predict(inference_row).shape == (1,)


def test_recursive_forecast_has_requested_length_and_nonnegative_predictions(
    trained_bundle,
):
    daily, _, _, artifact = trained_bundle
    start_date = daily["Date"].max() + pd.Timedelta(1, unit="D")

    forecast = forecast_demand(
        artifact,
        daily,
        product_id="P001",
        store_id="S001",
        horizon=7,
        start_date=start_date,
    )

    assert len(forecast) == 7
    assert forecast["Date"].is_monotonic_increasing
    assert (forecast["Forecast_Units"] >= 0).all()
    assert forecast["Promotion"].eq(False).all()


def test_forecast_does_not_read_actuals_after_start_date(trained_bundle):
    daily, _, _, artifact = trained_bundle
    start_date = daily["Date"].max() + pd.Timedelta(1, unit="D")
    baseline = forecast_demand(
        artifact, daily, "P001", "S001", 7, start_date=start_date
    )
    future_rows = []
    for offset in range(7):
        for store in ("S001", "S002"):
            for product in ("P001", "P002"):
                future_rows.append(
                    {
                        "Date": start_date + pd.Timedelta(offset, unit="D"),
                        "Store_ID": store,
                        "Product_ID": product,
                        "Units_Sold": 100000 + offset,
                        "Promotion": True,
                    }
                )
    with_future_actuals = pd.concat(
        [daily, pd.DataFrame(future_rows)], ignore_index=True
    )
    forecast_with_future = forecast_demand(
        artifact,
        with_future_actuals,
        "P001",
        "S001",
        7,
        start_date=start_date,
    )

    pd.testing.assert_frame_equal(baseline, forecast_with_future)


def test_unknown_product_store_combination_is_rejected(trained_bundle):
    daily, _, _, artifact = trained_bundle
    with pytest.raises(ValueError, match="Unknown product-store combination"):
        forecast_demand(
            artifact,
            daily,
            product_id="P999",
            store_id="S999",
            horizon=7,
        )


def test_recursive_holdout_evaluation_compares_model_and_baseline(trained_bundle):
    daily, _, splits, artifact = trained_bundle

    metrics, predictions = evaluate_holdout(
        artifact["model"], daily, splits.test
    )

    assert set(metrics) == {"random_forest", "seasonal_naive"}
    assert len(predictions) == len(splits.test)
    assert "MAE" in metrics["random_forest"]
    assert "WAPE_percent" in metrics["seasonal_naive"]


def test_mape_handles_zero_demand_without_division_errors():
    metrics = calculate_metrics(np.array([0.0, 4.0]), np.array([3.0, 5.0]))

    assert metrics["MAPE_percent"] == pytest.approx(25.0)
    assert np.isfinite(metrics["WAPE_percent"])

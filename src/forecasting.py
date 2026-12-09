"""Recursive demand forecasting with no future-actual access."""

from __future__ import annotations

from collections import deque
from typing import Any, Mapping

import numpy as np
import pandas as pd

from src.features import FEATURE_COLUMNS, complete_daily_history, make_feature_row


def recursive_forecast(
    model: Any | None,
    history: pd.DataFrame,
    horizon: int,
    product_id: str | None = None,
    store_id: str | None = None,
    start_date: pd.Timestamp | str | None = None,
    future_promotions: Mapping[Any, Any] | None = None,
) -> pd.DataFrame:
    """Forecast one or all known series, recursively feeding predictions back."""
    if isinstance(horizon, bool) or not isinstance(horizon, int) or horizon < 1:
        raise ValueError("horizon must be a positive integer")
    if (product_id is None) != (store_id is None):
        raise ValueError("product_id and store_id must be provided together")
    if history.empty:
        raise ValueError("Forecast history is empty")
    if "Date" not in history:
        raise ValueError("Forecast history must contain Date")

    raw_history = history.copy()
    raw_history["Date"] = pd.to_datetime(raw_history["Date"], errors="coerce")
    if raw_history["Date"].isna().any():
        raise ValueError("Forecast history contains invalid dates")
    if start_date is None:
        first_forecast_date = raw_history["Date"].max().normalize() + pd.Timedelta(
            1, unit="D"
        )
    else:
        first_forecast_date = pd.Timestamp(start_date).normalize()
    raw_history = raw_history.loc[raw_history["Date"] < first_forecast_date].copy()
    if raw_history.empty:
        raise ValueError("No historical data exists before the forecast start date")
    daily_history = complete_daily_history(raw_history)

    available_pairs = set(
        zip(daily_history["Store_ID"], daily_history["Product_ID"])
    )
    if product_id is not None and store_id is not None:
        requested_pairs = [(str(store_id), str(product_id))]
        if requested_pairs[0] not in available_pairs:
            raise ValueError(
                f"Unknown product-store combination: {product_id}/{store_id}"
            )
    else:
        requested_pairs = sorted(available_pairs)

    first_history_date = first_forecast_date - pd.Timedelta(28, unit="D")
    forecast_dates = [
        first_forecast_date + pd.Timedelta(offset, unit="D")
        for offset in range(horizon)
    ]
    histories: dict[tuple[str, str], deque[float]] = {}
    grouped = {
        key: group.set_index("Date")["Units_Sold"].sort_index()
        for key, group in daily_history.groupby(["Store_ID", "Product_ID"], sort=True)
    }
    for pair in requested_pairs:
        series = grouped[pair]
        if series.index.min() > first_history_date:
            raise ValueError(
                f"At least 28 calendar days of history are required for "
                f"{pair[1]}/{pair[0]}"
            )
        dates = pd.date_range(first_history_date, periods=28, freq="D")
        previous = series.reindex(dates, fill_value=0.0).to_numpy(dtype=float)
        histories[pair] = deque(previous.tolist(), maxlen=28)

    output: list[dict[str, Any]] = []
    for forecast_date in forecast_dates:
        feature_rows = []
        promotions = []
        for store, product in requested_pairs:
            promotion = _future_promotion(
                future_promotions, forecast_date, store, product
            )
            promotions.append(promotion)
            feature_rows.append(
                make_feature_row(
                    forecast_date,
                    store,
                    product,
                    list(histories[(store, product)]),
                    promotion=promotion,
                )
            )

        if model is None:
            predictions = np.asarray(
                [histories[pair][-7] for pair in requested_pairs], dtype=float
            )
        else:
            estimator = model["model"] if isinstance(model, dict) else model
            prediction_frame = pd.DataFrame(feature_rows).loc[:, FEATURE_COLUMNS]
            predictions = np.asarray(estimator.predict(prediction_frame), dtype=float)
        predictions = np.maximum(predictions.reshape(-1), 0.0)

        for (store, product), prediction, promotion in zip(
            requested_pairs, predictions, promotions
        ):
            histories[(store, product)].append(float(prediction))
            output.append(
                {
                    "Date": forecast_date,
                    "Store_ID": store,
                    "Product_ID": product,
                    "Forecast_Units": float(prediction),
                    "Promotion": promotion,
                }
            )

    return pd.DataFrame(output).sort_values(
        ["Date", "Store_ID", "Product_ID"], ignore_index=True
    )


def forecast_demand(
    model: Any,
    history: pd.DataFrame,
    product_id: str,
    store_id: str,
    horizon: int,
    start_date: pd.Timestamp | str | None = None,
    future_promotions: Mapping[Any, Any] | None = None,
) -> pd.DataFrame:
    """Forecast a selected known product-store pair."""
    if model is None:
        raise ValueError("A trained model is required for Random Forest forecasts")
    return recursive_forecast(
        model=model,
        history=history,
        horizon=horizon,
        product_id=product_id,
        store_id=store_id,
        start_date=start_date,
        future_promotions=future_promotions,
    )


def seasonal_naive_forecast(
    history: pd.DataFrame,
    horizon: int,
    product_id: str | None = None,
    store_id: str | None = None,
    start_date: pd.Timestamp | str | None = None,
) -> pd.DataFrame:
    """Recursively repeat the demand from seven days earlier."""
    return recursive_forecast(
        model=None,
        history=history,
        horizon=horizon,
        product_id=product_id,
        store_id=store_id,
        start_date=start_date,
    )


def _future_promotion(
    promotions: Mapping[Any, Any] | None,
    forecast_date: pd.Timestamp,
    store_id: str,
    product_id: str,
) -> bool:
    if promotions is None:
        return False
    date_key = forecast_date.strftime("%Y-%m-%d")
    keys = ((store_id, product_id, date_key), date_key, forecast_date)
    raw_value = next((promotions[key] for key in keys if key in promotions), False)
    if isinstance(raw_value, (bool, np.bool_)):
        return bool(raw_value)
    if isinstance(raw_value, str):
        normalized = raw_value.strip().lower()
        if normalized in {"true", "1", "yes", "y", "on"}:
            return True
        if normalized in {"false", "0", "no", "n", "off", ""}:
            return False
    raise ValueError(f"Invalid future promotion value for {date_key}: {raw_value!r}")

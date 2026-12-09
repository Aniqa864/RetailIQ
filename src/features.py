"""Chronological, product-store-specific demand feature engineering."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FEATURE_INPUT_COLUMNS = ("Date", "Store_ID", "Product_ID", "Units_Sold")
CALENDAR_FEATURES = (
    "day_of_week",
    "day_of_month",
    "month",
    "quarter",
    "day_of_year",
    "is_weekend",
)
LAG_FEATURES = ("lag_1", "lag_7", "lag_14", "lag_28")
ROLLING_MEAN_FEATURES = ("rolling_mean_7", "rolling_mean_14", "rolling_mean_28")
ROLLING_STD_FEATURES = ("rolling_std_7", "rolling_std_14", "rolling_std_28")
CATEGORICAL_FEATURES = ("Store_ID", "Product_ID")
NUMERIC_FEATURES = (
    *CALENDAR_FEATURES,
    *LAG_FEATURES,
    *ROLLING_MEAN_FEATURES,
    *ROLLING_STD_FEATURES,
    "Promotion",
)
FEATURE_COLUMNS = (*CATEGORICAL_FEATURES, *NUMERIC_FEATURES)
TARGET_COLUMN = "Units_Sold"
DAILY_KEY_COLUMNS = ("Date", "Store_ID", "Product_ID")
ROLLING_WINDOWS = (7, 14, 28)


def _promotion_flags(values: pd.Series) -> pd.Series:
    lookup = {
        "true": True,
        "1": True,
        "yes": True,
        "y": True,
        "on": True,
        "false": False,
        "0": False,
        "no": False,
        "n": False,
        "off": False,
    }
    return (
        values.astype("string")
        .str.strip()
        .str.lower()
        .map(lookup)
        .astype("boolean")
        .fillna(False)
        .astype(bool)
    )


def complete_daily_history(data: pd.DataFrame) -> pd.DataFrame:
    """Validate daily demand and fill absent product-store dates with zero sales."""
    missing_columns = [
        column for column in FEATURE_INPUT_COLUMNS if column not in data.columns
    ]
    if missing_columns:
        raise ValueError(
            "Feature input is missing required columns: " + ", ".join(missing_columns)
        )

    frame = data.copy()
    frame["Date"] = pd.to_datetime(frame["Date"], errors="coerce")
    if frame["Date"].isna().any():
        raise ValueError("Feature input contains invalid dates")
    frame["Date"] = frame["Date"].dt.normalize()
    frame["Store_ID"] = frame["Store_ID"].astype("string").str.strip()
    frame["Product_ID"] = frame["Product_ID"].astype("string").str.strip()
    if (
        frame["Store_ID"].isna().any()
        or frame["Store_ID"].eq("").any()
        or frame["Product_ID"].isna().any()
        or frame["Product_ID"].eq("").any()
    ):
        raise ValueError("Store_ID and Product_ID must be non-empty")
    frame["Store_ID"] = frame["Store_ID"].astype(str)
    frame["Product_ID"] = frame["Product_ID"].astype(str)

    if frame.duplicated(list(DAILY_KEY_COLUMNS)).any():
        raise ValueError("Feature input must have unique daily product-store keys")
    sales = pd.to_numeric(frame["Units_Sold"], errors="coerce").astype(float)
    if sales.isna().any() or not np.isfinite(sales.to_numpy()).all():
        raise ValueError("Units_Sold must contain finite numeric values")
    if sales.lt(0).any():
        raise ValueError("Units_Sold cannot be negative")
    frame["Units_Sold"] = sales
    if "Promotion" in frame.columns:
        frame["Promotion"] = _promotion_flags(frame["Promotion"])
    else:
        frame["Promotion"] = False

    optional_labels = [
        column for column in ("Product_Name", "Category") if column in frame.columns
    ]
    groups: list[pd.DataFrame] = []
    for (store_id, product_id), group in frame.groupby(
        ["Store_ID", "Product_ID"], sort=True
    ):
        group = group.sort_values("Date").set_index("Date")
        calendar = pd.date_range(group.index.min(), group.index.max(), freq="D")
        expanded = group.reindex(calendar)
        expanded.index.name = "Date"
        expanded["Units_Sold"] = expanded["Units_Sold"].fillna(0.0)
        expanded["Promotion"] = (
            expanded["Promotion"].astype("boolean").fillna(False).astype(bool)
        )
        expanded["Store_ID"] = store_id
        expanded["Product_ID"] = product_id
        for label in optional_labels:
            known = group[label].dropna()
            expanded[label] = known.iloc[0] if not known.empty else "Unknown"
        groups.append(expanded.reset_index())

    result = pd.concat(groups, ignore_index=True)
    result["Date"] = pd.to_datetime(result["Date"])
    return result.sort_values(
        ["Date", "Store_ID", "Product_ID"], ignore_index=True
    )


def calendar_features(date: pd.Timestamp | str) -> dict[str, int]:
    """Return calendar predictors for one forecast date."""
    timestamp = pd.Timestamp(date)
    return {
        "day_of_week": int(timestamp.dayofweek),
        "day_of_month": int(timestamp.day),
        "month": int(timestamp.month),
        "quarter": int(timestamp.quarter),
        "day_of_year": int(timestamp.dayofyear),
        "is_weekend": int(timestamp.dayofweek >= 5),
    }


def make_feature_row(
    date: pd.Timestamp | str,
    store_id: str,
    product_id: str,
    previous_sales: list[float],
    promotion: bool = False,
) -> dict[str, Any]:
    """Build one inference row from exactly the 28 preceding daily targets."""
    if len(previous_sales) < 28:
        raise ValueError("At least 28 days of prior sales are required")
    recent = np.asarray(previous_sales[-28:], dtype=float)
    if not np.isfinite(recent).all() or (recent < 0).any():
        raise ValueError("Prior sales must be finite and non-negative")

    row: dict[str, Any] = {
        "Store_ID": str(store_id),
        "Product_ID": str(product_id),
        **calendar_features(date),
        "lag_1": float(recent[-1]),
        "lag_7": float(recent[-7]),
        "lag_14": float(recent[-14]),
        "lag_28": float(recent[-28]),
        "Promotion": bool(promotion),
    }
    for window in ROLLING_WINDOWS:
        values = recent[-window:]
        row[f"rolling_mean_{window}"] = float(values.mean())
        row[f"rolling_std_{window}"] = float(values.std(ddof=1))
    return row


def build_features(data: pd.DataFrame, drop_incomplete: bool = True) -> pd.DataFrame:
    """Create leak-free calendar, lag, and rolling features for each series."""
    frame = complete_daily_history(data)
    groups = ["Store_ID", "Product_ID"]
    frame = frame.sort_values([*groups, "Date"], ignore_index=True)
    calendar = frame["Date"].dt
    frame["day_of_week"] = calendar.dayofweek.astype("int8")
    frame["day_of_month"] = calendar.day.astype("int8")
    frame["month"] = calendar.month.astype("int8")
    frame["quarter"] = calendar.quarter.astype("int8")
    frame["day_of_year"] = calendar.dayofyear.astype("int16")
    frame["is_weekend"] = calendar.dayofweek.ge(5).astype("int8")

    grouped_sales = frame.groupby(groups, sort=False)["Units_Sold"]
    for lag in (1, 7, 14, 28):
        frame[f"lag_{lag}"] = grouped_sales.shift(lag)

    for window in ROLLING_WINDOWS:
        frame[f"rolling_mean_{window}"] = grouped_sales.transform(
            lambda values: values.shift(1).rolling(
                window=window, min_periods=window
            ).mean()
        )
        frame[f"rolling_std_{window}"] = grouped_sales.transform(
            lambda values: values.shift(1).rolling(
                window=window, min_periods=window
            ).std(ddof=1)
        )

    frame["Promotion"] = frame["Promotion"].astype(bool)
    if drop_incomplete:
        frame = frame.dropna(
            subset=[*LAG_FEATURES, *ROLLING_MEAN_FEATURES, *ROLLING_STD_FEATURES]
        )
    return frame.sort_values(
        ["Date", "Store_ID", "Product_ID"], ignore_index=True
    )


def run_feature_pipeline(
    input_path: str | Path | None = None,
    output_path: str | Path | None = None,
) -> pd.DataFrame:
    """Read the Phase 2 daily data and save the complete feature dataset."""
    source = Path(input_path) if input_path else (
        PROJECT_ROOT / "data" / "processed" / "retail_sales_daily.csv"
    )
    destination = Path(output_path) if output_path else (
        PROJECT_ROOT / "data" / "processed" / "retail_sales_features.csv"
    )
    if not source.is_file():
        raise FileNotFoundError(f"Daily sales dataset does not exist: {source}")
    daily = pd.read_csv(source, parse_dates=["Date"])
    features = build_features(daily)
    if features.empty:
        raise ValueError("No complete feature rows remain; at least 29 daily rows are needed")
    destination.parent.mkdir(parents=True, exist_ok=True)
    features.to_csv(destination, index=False, date_format="%Y-%m-%d")
    print(f"Daily input rows: {len(daily):,}")
    print(f"Feature rows: {len(features):,}")
    print(f"Feature columns: {len(FEATURE_COLUMNS)} (target: {TARGET_COLUMN})")
    print(f"Saved feature dataset: {destination}")
    return features


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="Daily sales CSV path.")
    parser.add_argument("--output", type=Path, help="Feature dataset output path.")
    args = parser.parse_args()
    run_feature_pipeline(args.input, args.output)


if __name__ == "__main__":
    main()

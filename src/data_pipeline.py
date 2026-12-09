"""Retail CSV validation, reproducible sample generation, and daily aggregation."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REQUIRED_COLUMNS = (
    "Date",
    "Store_ID",
    "Product_ID",
    "Product_Name",
    "Category",
    "Units_Sold",
    "Unit_Price",
    "Promotion",
    "Current_Stock",
    "Lead_Time_Days",
    "Ordering_Cost",
    "Annual_Holding_Cost",
)

_PRODUCTS = (
    ("P001", "Everyday Bread", "Grocery", 18.0, 2.49),
    ("P002", "Ground Coffee", "Grocery", 12.0, 8.99),
    ("P003", "Sparkling Water", "Beverages", 24.0, 1.49),
    ("P004", "Orange Juice", "Beverages", 14.0, 3.79),
    ("P005", "Laundry Detergent", "Household", 8.0, 11.99),
    ("P006", "Paper Towels", "Household", 11.0, 6.49),
    ("P007", "Cotton T-Shirt", "Apparel", 9.0, 14.99),
    ("P008", "Denim Jeans", "Apparel", 5.0, 39.99),
    ("P009", "Shampoo", "Personal Care", 10.0, 7.49),
    ("P010", "Toothpaste", "Personal Care", 16.0, 3.29),
)

_STORES = (
    ("S001", 0.88),
    ("S002", 1.02),
    ("S003", 1.14),
    ("S004", 0.96),
    ("S005", 1.21),
)

_NUMERIC_RULES = {
    "Units_Sold": (0.0, 0.0, False),
    "Unit_Price": (0.0, 1.0, True),
    "Current_Stock": (0.0, 0.0, False),
    "Lead_Time_Days": (0.0, 1.0, True),
    "Ordering_Cost": (0.0, 1.0, True),
    "Annual_Holding_Cost": (0.0, 1.0, True),
}


def generate_synthetic_data(
    start_date: str = "2024-01-01",
    end_date: str = "2025-12-31",
    seed: int = 42,
) -> pd.DataFrame:
    """Generate seeded daily sales for five stores and ten products."""
    dates = pd.date_range(start=start_date, end=end_date, freq="D")
    if dates.empty:
        raise ValueError("start_date must be on or before end_date")

    rng = np.random.default_rng(seed)
    weekdays = np.array([1.02, 1.00, 1.02, 1.06, 1.13, 1.19, 0.82])
    day_of_year = dates.dayofyear.to_numpy()
    annual_seasonality = 1.0 + 0.16 * np.sin(
        2.0 * np.pi * (day_of_year - 25) / 365.25
    )
    holiday_uplift = np.where(dates.month.isin([11, 12]), 1.22, 1.0)
    weekly_seasonality = weekdays[dates.dayofweek.to_numpy()]
    date_factors = annual_seasonality * holiday_uplift * weekly_seasonality

    records: list[dict[str, Any]] = []
    for store_id, store_factor in _STORES:
        lead_time = int(rng.integers(2, 9))
        ordering_cost = round(float(rng.uniform(18.0, 48.0)), 2)
        for product_id, name, category, base_demand, unit_price in _PRODUCTS:
            promotion = rng.random(len(dates)) < 0.12
            promotion_factor = np.where(promotion, 1.28, 1.0)
            expected_units = (
                base_demand * store_factor * date_factors * promotion_factor
            )
            units = rng.poisson(expected_units)
            prices = np.maximum(
                0.01, unit_price * rng.normal(loc=1.0, scale=0.018, size=len(dates))
            )
            stocks = rng.integers(10, 181, size=len(dates))
            holding_cost = round(unit_price * 0.18, 2)

            records.extend(
                {
                    "Date": date.strftime("%Y-%m-%d"),
                    "Store_ID": store_id,
                    "Product_ID": product_id,
                    "Product_Name": name,
                    "Category": category,
                    "Units_Sold": int(sold),
                    "Unit_Price": round(float(price), 2),
                    "Promotion": bool(on_promotion),
                    "Current_Stock": int(stock),
                    "Lead_Time_Days": lead_time,
                    "Ordering_Cost": ordering_cost,
                    "Annual_Holding_Cost": holding_cost,
                }
                for date, sold, price, on_promotion, stock in zip(
                    dates, units, prices, promotion, stocks
                )
            )

    return pd.DataFrame.from_records(records, columns=REQUIRED_COLUMNS)


def preprocess_data(
    data: pd.DataFrame, source: str = "Imported CSV"
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Clean retail rows, remove exact duplicates, and aggregate daily sales."""
    missing_columns = [column for column in REQUIRED_COLUMNS if column not in data]
    if missing_columns:
        raise ValueError(
            "CSV is missing required columns: " + ", ".join(missing_columns)
        )

    frame = data.loc[:, REQUIRED_COLUMNS].copy()
    input_rows = len(frame)
    frame = frame.drop_duplicates(keep="first").copy()
    exact_duplicates_removed = input_rows - len(frame)

    frame["Date"] = pd.to_datetime(frame["Date"], errors="coerce")
    invalid_dates_removed = int(frame["Date"].isna().sum())
    frame = frame.loc[frame["Date"].notna()].copy()
    if frame.empty:
        raise ValueError("No rows with valid dates remain after preprocessing")
    frame["Date"] = frame["Date"].dt.normalize()

    numeric_values_repaired = 0
    for column, (minimum, default, strict_minimum) in _NUMERIC_RULES.items():
        values = pd.to_numeric(frame[column], errors="coerce").astype(float)
        finite = np.isfinite(values.to_numpy())
        valid = values.gt(minimum) if strict_minimum else values.ge(minimum)
        invalid = values.isna() | ~finite | ~valid
        numeric_values_repaired += int(invalid.sum())
        values = values.where(~invalid)
        median = values.median()
        fill_value = float(median) if pd.notna(median) else default
        frame[column] = values.fillna(fill_value)

    frame["Units_Sold"] = frame["Units_Sold"].round().astype("int64")
    frame["Current_Stock"] = frame["Current_Stock"].round().astype("int64")
    frame["Lead_Time_Days"] = (
        frame["Lead_Time_Days"].round().clip(lower=1).astype("int64")
    )

    missing_labels_filled = 0
    label_defaults = {
        "Store_ID": "UNKNOWN",
        "Product_ID": "UNKNOWN",
        "Product_Name": "Unknown Product",
        "Category": "Unknown",
    }
    for column, default in label_defaults.items():
        labels = frame[column].astype("string").str.strip()
        missing = labels.isna() | labels.eq("")
        missing_labels_filled += int(missing.sum())
        frame[column] = labels.mask(missing, default).astype(str)

    promotion_lookup = {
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
    promotion_text = frame["Promotion"].astype("string").str.strip().str.lower()
    promotion_values = promotion_text.map(promotion_lookup)
    promotion_values_defaulted = int(promotion_values.isna().sum())
    frame["Promotion"] = promotion_values.astype("boolean").fillna(False).astype(bool)

    frame["_Revenue"] = frame["Units_Sold"] * frame["Unit_Price"]
    frame["_Weighted_Price"] = frame["_Revenue"]
    rows_after_cleaning = len(frame)
    daily = (
        frame.groupby(["Date", "Store_ID", "Product_ID"], as_index=False, sort=True)
        .agg(
            Product_Name=("Product_Name", "first"),
            Category=("Category", "first"),
            Units_Sold=("Units_Sold", "sum"),
            _Revenue=("_Revenue", "sum"),
            _Weighted_Price=("_Weighted_Price", "sum"),
            _Mean_Price=("Unit_Price", "mean"),
            Promotion=("Promotion", "max"),
            Current_Stock=("Current_Stock", "last"),
            Lead_Time_Days=("Lead_Time_Days", "median"),
            Ordering_Cost=("Ordering_Cost", "median"),
            Annual_Holding_Cost=("Annual_Holding_Cost", "median"),
        )
    )
    daily["Unit_Price"] = np.where(
        daily["Units_Sold"].gt(0),
        daily["_Weighted_Price"] / daily["Units_Sold"].where(
            daily["Units_Sold"].gt(0), 1
        ),
        daily["_Mean_Price"],
    )
    daily["Lead_Time_Days"] = daily["Lead_Time_Days"].round().clip(lower=1).astype(
        "int64"
    )
    daily = daily.loc[:, REQUIRED_COLUMNS].sort_values(
        ["Date", "Store_ID", "Product_ID"], ignore_index=True
    )

    summary: dict[str, Any] = {
        "source": source,
        "records_read": input_rows,
        "exact_duplicates_removed": exact_duplicates_removed,
        "invalid_dates_removed": invalid_dates_removed,
        "numeric_values_repaired": numeric_values_repaired,
        "promotion_values_defaulted": promotion_values_defaulted,
        "missing_labels_filled": missing_labels_filled,
        "records_after_cleaning": rows_after_cleaning,
        "daily_product_store_rows": len(daily),
        "date_start": daily["Date"].min().strftime("%Y-%m-%d") if not daily.empty else None,
        "date_end": daily["Date"].max().strftime("%Y-%m-%d") if not daily.empty else None,
    }
    return daily, summary


def run_pipeline(
    input_csv: str | Path | None = None,
    project_root: str | Path = PROJECT_ROOT,
) -> dict[str, Any]:
    """Load/generate input, preprocess it, and persist the Phase 2 outputs."""
    root = Path(project_root)
    raw_dir = root / "data" / "raw"
    processed_dir = root / "data" / "processed"
    reports_dir = root / "reports"
    raw_dir.mkdir(parents=True, exist_ok=True)
    processed_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    if input_csv is None:
        data = generate_synthetic_data()
        source = "Synthetic data (seed=42; generated by RetailIQ)"
        raw_path = raw_dir / "synthetic_retail_sales.csv"
        data.to_csv(raw_path, index=False)
    else:
        input_path = Path(input_csv).expanduser()
        if not input_path.is_file():
            raise FileNotFoundError(f"Input CSV does not exist: {input_path}")
        data = pd.read_csv(input_path)
        source = f"Imported CSV: {input_path.name}"
        raw_path = input_path.resolve()

    daily, summary = preprocess_data(data, source=source)
    processed_path = processed_dir / "retail_sales_daily.csv"
    daily.to_csv(processed_path, index=False, date_format="%Y-%m-%d")
    summary["raw_file"] = str(raw_path)
    summary["processed_file"] = str(processed_path)
    summary_path = reports_dir / "data_quality_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    from src.eda import generate_eda

    eda = generate_eda(
        daily,
        reports_dir=reports_dir,
        figures_dir=reports_dir / "figures",
        source=source,
    )
    return {
        "data": daily,
        "summary": summary,
        "eda": eda,
        "raw_path": raw_path,
        "processed_path": processed_path,
        "summary_path": summary_path,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input-csv",
        type=Path,
        help="Import a retail CSV; omit to use the reproducible synthetic dataset.",
    )
    args = parser.parse_args()
    result = run_pipeline(input_csv=args.input_csv)
    summary = result["summary"]
    print(f"Source: {summary['source']}")
    print(f"Input rows: {summary['records_read']:,}")
    print(f"Daily product-store rows: {summary['daily_product_store_rows']:,}")
    print(f"Processed data: {result['processed_path']}")
    print(f"Data-quality report: {result['summary_path']}")
    print(f"EDA statistics: {result['eda']['statistics_path']}")
    print(f"EDA charts: {len(result['eda']['figure_files'])}")


if __name__ == "__main__":
    main()

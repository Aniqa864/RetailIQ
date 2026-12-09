"""Generate RetailIQ exploratory statistics and saved charts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd

from src.data_pipeline import REQUIRED_COLUMNS


def generate_eda(
    daily_data: pd.DataFrame,
    reports_dir: str | Path,
    figures_dir: str | Path | None = None,
    source: str = "Unknown source",
) -> dict[str, Any]:
    """Write observed sales summaries and EDA figures; return their locations."""
    missing_columns = [column for column in REQUIRED_COLUMNS if column not in daily_data]
    if missing_columns:
        raise ValueError(
            "Daily data is missing required columns: " + ", ".join(missing_columns)
        )
    if daily_data.empty:
        raise ValueError("Cannot generate EDA for an empty dataset")

    report_path = Path(reports_dir)
    figure_path = Path(figures_dir) if figures_dir else report_path / "figures"
    report_path.mkdir(parents=True, exist_ok=True)
    figure_path.mkdir(parents=True, exist_ok=True)

    frame = daily_data.copy()
    frame["Date"] = pd.to_datetime(frame["Date"], errors="raise")
    frame["Revenue"] = frame["Units_Sold"] * frame["Unit_Price"]
    daily = frame.groupby("Date", as_index=False).agg(
        Units_Sold=("Units_Sold", "sum"), Revenue=("Revenue", "sum")
    )
    monthly = (
        frame.assign(Month=frame["Date"].dt.to_period("M").dt.to_timestamp())
        .groupby("Month", as_index=False)
        .agg(Units_Sold=("Units_Sold", "sum"), Revenue=("Revenue", "sum"))
    )
    product = (
        frame.groupby(["Product_ID", "Product_Name"], as_index=False)
        .agg(Units_Sold=("Units_Sold", "sum"), Revenue=("Revenue", "sum"))
        .sort_values("Revenue", ascending=False)
    )
    store = (
        frame.groupby("Store_ID", as_index=False)
        .agg(Units_Sold=("Units_Sold", "sum"), Revenue=("Revenue", "sum"))
        .sort_values("Revenue", ascending=False)
    )
    category = (
        frame.groupby("Category", as_index=False)
        .agg(Units_Sold=("Units_Sold", "sum"), Revenue=("Revenue", "sum"))
        .sort_values("Revenue", ascending=False)
    )
    seasonal = (
        frame.assign(Month_Number=frame["Date"].dt.month)
        .groupby("Month_Number", as_index=False)
        .agg(Units_Sold=("Units_Sold", "mean"), Revenue=("Revenue", "mean"))
    )
    promotion = (
        frame.groupby("Promotion", as_index=False)
        .agg(
            Observations=("Units_Sold", "size"),
            Mean_Units_Sold=("Units_Sold", "mean"),
            Mean_Revenue=("Revenue", "mean"),
        )
        .sort_values("Promotion")
    )

    stats: dict[str, Any] = {
        "source": source,
        "date_start": frame["Date"].min().strftime("%Y-%m-%d"),
        "date_end": frame["Date"].max().strftime("%Y-%m-%d"),
        "daily_product_store_rows": int(len(frame)),
        "unique_dates": int(frame["Date"].nunique()),
        "store_count": int(frame["Store_ID"].nunique()),
        "product_count": int(frame["Product_ID"].nunique()),
        "category_count": int(frame["Category"].nunique()),
        "total_units_sold": int(frame["Units_Sold"].sum()),
        "total_revenue": round(float(frame["Revenue"].sum()), 2),
        "mean_daily_units_sold": round(float(daily["Units_Sold"].mean()), 2),
        "mean_daily_revenue": round(float(daily["Revenue"].mean()), 2),
        "top_products_by_revenue": product.head(10).to_dict(orient="records"),
        "store_performance": store.to_dict(orient="records"),
        "category_performance": category.to_dict(orient="records"),
        "seasonal_monthly_averages": seasonal.to_dict(orient="records"),
        "promotion_comparison": promotion.to_dict(orient="records"),
    }
    stats_file = report_path / "eda_statistics.json"
    stats_file.write_text(json.dumps(stats, indent=2), encoding="utf-8")

    fig, axes = plt.subplots(2, 1, figsize=(12, 8), sharex=True)
    axes[0].plot(daily["Date"], daily["Units_Sold"], color="#087e8b", linewidth=1)
    axes[0].set_ylabel("Units sold")
    axes[0].set_title("Daily Retail Sales")
    axes[1].plot(daily["Date"], daily["Revenue"], color="#243b53", linewidth=1)
    axes[1].set_ylabel("Revenue")
    axes[1].set_xlabel("Date")
    fig.tight_layout()
    _save_figure(fig, figure_path / "daily_sales_trend.png")

    fig, axis = plt.subplots(figsize=(12, 5))
    axis.bar(monthly["Month"], monthly["Revenue"], color="#087e8b", width=22)
    axis.set(title="Monthly Revenue", xlabel="Month", ylabel="Revenue")
    fig.autofmt_xdate()
    fig.tight_layout()
    _save_figure(fig, figure_path / "monthly_revenue_trend.png")

    top_products = product.head(10).sort_values("Revenue")
    fig, axis = plt.subplots(figsize=(10, 6))
    axis.barh(top_products["Product_Name"], top_products["Revenue"], color="#087e8b")
    axis.set(title="Top Products by Revenue", xlabel="Revenue", ylabel="Product")
    fig.tight_layout()
    _save_figure(fig, figure_path / "product_performance.png")

    fig, axis = plt.subplots(figsize=(9, 5))
    axis.bar(store["Store_ID"], store["Revenue"], color="#2f5061")
    axis.set(title="Store Revenue Comparison", xlabel="Store", ylabel="Revenue")
    fig.tight_layout()
    _save_figure(fig, figure_path / "store_performance.png")

    fig, axis = plt.subplots(figsize=(9, 5))
    axis.bar(category["Category"], category["Revenue"], color="#087e8b")
    axis.set(title="Category Revenue", xlabel="Category", ylabel="Revenue")
    axis.tick_params(axis="x", rotation=20)
    fig.tight_layout()
    _save_figure(fig, figure_path / "category_performance.png")

    fig, axes = plt.subplots(1, 2, figsize=(12, 5))
    axes[0].plot(seasonal["Month_Number"], seasonal["Revenue"], marker="o")
    axes[0].set(
        title="Average Daily Revenue by Month",
        xlabel="Calendar month",
        ylabel="Average revenue",
        xticks=range(1, 13),
    )
    promotion_labels = [
        "Promotion" if promoted else "No promotion"
        for promoted in promotion["Promotion"]
    ]
    axes[1].bar(
        promotion_labels, promotion["Mean_Units_Sold"], color=["#829ab1", "#087e8b"]
    )
    axes[1].set(title="Average Units per Observation", ylabel="Units sold")
    fig.tight_layout()
    _save_figure(fig, figure_path / "seasonal_promotion_patterns.png")

    return {
        "statistics_path": stats_file,
        "figures_dir": figure_path,
        "figure_files": sorted(figure_path.glob("*.png")),
        "statistics": stats,
    }


def _save_figure(figure: plt.Figure, path: Path) -> None:
    figure.savefig(path, dpi=140, bbox_inches="tight")
    plt.close(figure)

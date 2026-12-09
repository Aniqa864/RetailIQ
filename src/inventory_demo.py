"""Run one end-to-end inventory optimization and persist its recommendation."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd

from src.database import (
    DEFAULT_DATABASE_PATH,
    DEFAULT_SALES_PATH,
    get_inventory_parameters,
    get_inventory_record,
    initialize_database,
    save_recommendation,
)
from src.inventory import optimize_inventory
from src.model_training import load_model

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL_PATH = PROJECT_ROOT / "models" / "retail_rf_pipeline.joblib"


def run_inventory_demo(
    product_id: str = "P001",
    store_id: str = "S001",
    db_path: str | Path | None = None,
    daily_path: str | Path | None = None,
    model_path: str | Path | None = None,
) -> dict[str, Any]:
    """Load persisted stock, forecast from the saved model, and save a decision."""
    sales_path = Path(daily_path) if daily_path else DEFAULT_SALES_PATH
    artifact_path = Path(model_path) if model_path else DEFAULT_MODEL_PATH
    database_path = Path(db_path) if db_path else DEFAULT_DATABASE_PATH
    daily_sales = pd.read_csv(sales_path, parse_dates=["Date"])
    initialize_database(data_path=sales_path, db_path=database_path)
    record = get_inventory_record(product_id, store_id, database_path)
    parameters = get_inventory_parameters(product_id, store_id, database_path)
    if record is None or parameters is None:
        raise ValueError(f"No inventory record exists for {product_id}/{store_id}")
    model = load_model(artifact_path)
    recommendation = optimize_inventory(
        product_id=product_id,
        store_id=store_id,
        current_stock=record["on_hand_stock"],
        on_order_stock=record["on_order_stock"],
        backorders=record["backorders"],
        lead_time_days=record["lead_time_days"],
        ordering_cost=record["ordering_cost"],
        annual_holding_cost_per_unit=record["annual_holding_cost_per_unit"],
        service_level=parameters["service_level"],
        demand_history_window_days=parameters["demand_history_window_days"],
        daily_sales=daily_sales,
        model=model,
    )
    recommendation["inventory_source"] = record["inventory_source"]
    recommendation["sales_cutoff_date"] = record["sales_cutoff_date"]
    recommendation_id = save_recommendation(recommendation, database_path)
    return {
        "recommendation_id": recommendation_id,
        "recommendation": recommendation,
        "database_path": str(database_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product-id", default="P001")
    parser.add_argument("--store-id", default="S001")
    parser.add_argument("--database", type=Path)
    args = parser.parse_args()
    result = run_inventory_demo(
        product_id=args.product_id,
        store_id=args.store_id,
        db_path=args.database,
    )
    recommendation = result["recommendation"]
    print(f"Recommendation ID: {result['recommendation_id']}")
    print(f"Inventory database: {result['database_path']}")
    print(f"Product/store: {recommendation['product_id']}/{recommendation['store_id']}")
    print(f"Historical reference date: {recommendation['historical_reference_date']}")
    print(f"Forecast start date: {recommendation['forecast_start_date']}")
    print(
        "Forecasted lead-time demand: "
        f"{recommendation['forecasted_demand_during_lead_time']:.2f}"
    )
    print(f"Safety stock: {recommendation['safety_stock']:.2f}")
    print(f"Reorder point: {recommendation['reorder_point']:.2f}")
    print(f"EOQ: {recommendation['eoq']:.2f}")
    print(f"Inventory position: {recommendation['inventory_position']}")
    print(f"Days of stock: {recommendation['days_of_stock_remaining']}")
    print(f"Stock status: {recommendation['stock_status']}")
    print(f"Recommended order quantity: {recommendation['recommended_order_quantity']}")
    print(f"Explanation: {recommendation['recommendation_explanation']}")
    print(f"Generated at UTC: {recommendation['generated_at_utc']}")
    print(f"Result: {json.dumps(recommendation, allow_nan=False)}")


if __name__ == "__main__":
    main()

import json

import pandas as pd
import pytest
import sqlite3

from src.database import (
    foreign_keys_enabled,
    get_inventory,
    get_inventory_parameters,
    get_inventory_record,
    get_products,
    get_recommendation_history,
    get_stores,
    initialize_database,
    save_recommendation,
    update_inventory_parameters,
    update_stock_quantities,
)


@pytest.fixture
def initialized_database(tmp_path):
    rows = []
    for day in pd.date_range("2025-01-01", periods=5, freq="D"):
        for product_id, name, category in (
            ("P001", "Test Bread", "Grocery"),
            ("P002", "Test Juice", "Beverages"),
        ):
            for store_id in ("S001", "S002"):
                rows.append(
                    {
                        "Date": day,
                        "Store_ID": store_id,
                        "Product_ID": product_id,
                        "Product_Name": name,
                        "Category": category,
                        "Units_Sold": 5,
                        "Unit_Price": 3.0,
                        "Promotion": False,
                        "Current_Stock": 22,
                        "Lead_Time_Days": 4,
                        "Ordering_Cost": 25.0,
                        "Annual_Holding_Cost": 1.2,
                    }
                )
    sales_path = tmp_path / "daily_sales.csv"
    pd.DataFrame(rows).to_csv(sales_path, index=False)
    database_path = tmp_path / "database" / "retailiq.sqlite3"
    counts = initialize_database(
        data_path=sales_path,
        db_path=database_path,
        source_label="Synthetic demonstration test data",
    )
    return sales_path, database_path, counts


def _recommendation(product_id="P001", store_id="S001"):
    return {
        "product_id": product_id,
        "store_id": store_id,
        "current_stock": 12,
        "on_order_stock": 2,
        "backorders": 1,
        "lead_time_days": 4,
        "ordering_cost": 25.0,
        "annual_holding_cost_per_unit": 1.2,
        "service_level": 0.95,
        "historical_reference_date": "2025-01-05",
        "forecast_start_date": "2025-01-06",
        "demand_history_window_days": 90,
        "historical_daily_demand_std_dev": 2.0,
        "safety_stock": 13.1592,
        "forecasted_demand_during_lead_time": 30.0,
        "reorder_point": 43.1592,
        "estimated_annual_demand": 1825.0,
        "eoq": 275.0,
        "inventory_position": 13,
        "order_up_to_level": 318.1592,
        "days_of_stock_remaining": 2.4,
        "stock_status": "Reorder Required",
        "recommended_order_quantity": 306,
        "recommendation_explanation": "Inventory is at or below reorder point.",
        "forecasted_daily_demand": [],
    }


def test_database_initialization_schema_and_foreign_key_enforcement(
    initialized_database,
):
    _, database_path, counts = initialized_database

    assert counts == {
        "products": 2,
        "stores": 2,
        "inventory": 4,
        "inventory_parameters": 4,
        "replenishment_recommendations": 0,
    }
    assert foreign_keys_enabled(database_path)
    assert len(get_products(database_path)) == 2
    assert len(get_stores(database_path)) == 2
    assert len(get_inventory(db_path=database_path)) == 4
    record = get_inventory_record("P001", "S001", database_path)
    assert record["sales_cutoff_date"] == "2025-01-05"
    assert record["inventory_source"] == "Synthetic demonstration test data"


def test_initialization_is_idempotent_and_preserves_user_updates(
    initialized_database,
):
    sales_path, database_path, _ = initialized_database
    update_stock_quantities(
        "P001",
        "S001",
        on_hand_stock=77,
        on_order_stock=9,
        backorders=3,
        db_path=database_path,
    )
    update_inventory_parameters(
        "P001",
        "S001",
        service_level=0.99,
        demand_history_window_days=180,
        db_path=database_path,
    )

    counts = initialize_database(
        data_path=sales_path,
        db_path=database_path,
        source_label="Synthetic demonstration test data",
    )
    record = get_inventory_record("P001", "S001", database_path)
    parameters = get_inventory_parameters("P001", "S001", database_path)

    assert counts["products"] == 2
    assert counts["stores"] == 2
    assert counts["inventory"] == 4
    assert record["on_hand_stock"] == 77
    assert record["on_order_stock"] == 9
    assert record["backorders"] == 3
    assert record["sales_cutoff_date"] == "2025-01-05"
    assert parameters["service_level"] == 0.99
    assert parameters["demand_history_window_days"] == 180


def test_inventory_and_parameter_updates_are_persistent_and_filtered(
    initialized_database,
):
    _, database_path, _ = initialized_database
    update_stock_quantities(
        "P002", "S002", on_hand_stock=41, db_path=database_path
    )
    update_inventory_parameters(
        "P002", "S002", service_level=0.90, db_path=database_path
    )

    assert get_inventory_record("P002", "S002", database_path)["on_hand_stock"] == 41
    assert get_inventory_parameters("P002", "S002", database_path)[
        "service_level"
    ] == 0.90
    assert len(get_inventory(product_id="P001", db_path=database_path)) == 2
    assert len(get_inventory(store_id="S001", db_path=database_path)) == 2
    assert len(
        get_inventory(
            product_id="P001", store_id="S001", db_path=database_path
        )
    ) == 1


def test_database_rejects_invalid_updates_and_unknown_records(initialized_database):
    _, database_path, _ = initialized_database

    with pytest.raises(ValueError, match="on_hand_stock must be at least 0"):
        update_stock_quantities(
            "P001", "S001", on_hand_stock=-1, db_path=database_path
        )
    with pytest.raises(ValueError, match="service_level must be one of"):
        update_inventory_parameters(
            "P001", "S001", service_level=0.92, db_path=database_path
        )
    with pytest.raises(KeyError, match="Inventory record not found"):
        update_stock_quantities(
            "P999", "S001", on_hand_stock=2, db_path=database_path
        )


def test_recommendation_history_persists_structured_result(initialized_database):
    _, database_path, _ = initialized_database
    recommendation = _recommendation()

    recommendation_id = save_recommendation(recommendation, database_path)
    history = get_recommendation_history(
        product_id="P001",
        store_id="S001",
        db_path=database_path,
    )
    persisted = get_recommendation_history(db_path=database_path)[0]

    assert recommendation_id == persisted["recommendation_id"]
    assert len(history) == 1
    assert history[0]["historical_reference_date"] == "2025-01-05"
    assert history[0]["recommendation"]["recommended_order_quantity"] == 306
    assert json.loads(json.dumps(history[0]["recommendation"]))["product_id"] == "P001"


def test_recommendation_foreign_key_prevents_unknown_pair(initialized_database):
    _, database_path, _ = initialized_database
    with pytest.raises(sqlite3.IntegrityError):
        save_recommendation(
            _recommendation(product_id="P999"),
            database_path,
        )


def test_database_schema_has_composite_inventory_key(initialized_database):
    _, database_path, _ = initialized_database
    with sqlite3.connect(database_path) as connection:
        inventory_info = connection.execute("PRAGMA table_info(inventory)").fetchall()
        primary_key_columns = [
            row[1] for row in sorted(inventory_info, key=lambda row: row[5]) if row[5]
        ]

    assert primary_key_columns == ["product_id", "store_id"]

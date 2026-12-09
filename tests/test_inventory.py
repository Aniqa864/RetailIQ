import json

import numpy as np
import pandas as pd
import pytest

from src.database import (
    DEFAULT_SALES_PATH,
    get_inventory_parameters,
    get_inventory_record,
    get_recommendation_history,
    initialize_database,
    save_recommendation,
)
from src.inventory import (
    calculate_days_of_stock,
    calculate_eoq,
    calculate_inventory_position,
    calculate_recommended_order_quantity,
    calculate_reorder_point,
    calculate_safety_stock,
    classify_inventory_status,
    optimize_inventory,
)
from src.model_training import load_model

PROJECT_ROOT = DEFAULT_SALES_PATH.resolve().parents[2]
MODEL_PATH = PROJECT_ROOT / "models" / "retail_rf_pipeline.joblib"


class FixedDemandModel:
    def __init__(self, daily_demand):
        self.daily_demand = daily_demand

    def predict(self, features):
        return np.full(len(features), self.daily_demand, dtype=float)


def _historical_sales(days=120, demand_fn=None):
    rows = []
    start = pd.Timestamp("2025-01-01")
    for offset in range(days):
        rows.append(
            {
                "Date": start + pd.Timedelta(offset, unit="D"),
                "Store_ID": "S001",
                "Product_ID": "P001",
                "Units_Sold": float(
                    demand_fn(offset) if demand_fn else 8 + offset % 5
                ),
                "Promotion": False,
            }
        )
    return pd.DataFrame(rows)


def test_safety_stock_reorder_point_and_eoq_formulas():
    sigma = 4.0
    lead_time = 9
    safety = calculate_safety_stock(sigma, lead_time, 0.95)
    forecast_demand = 62.5

    assert safety == pytest.approx(1.6449 * sigma * np.sqrt(lead_time))
    assert calculate_reorder_point(forecast_demand, safety) == pytest.approx(
        forecast_demand + safety
    )
    assert calculate_eoq(3650, 40, 2) == pytest.approx(np.sqrt(146000))


def test_inventory_position_order_quantity_days_and_status_thresholds():
    position = calculate_inventory_position(
        on_hand_stock=20, on_order_stock=15, backorders=4
    )

    assert position == 31
    assert calculate_recommended_order_quantity(90, 100, 50) == 60
    assert calculate_recommended_order_quantity(70, 100, 50) == 80
    assert calculate_recommended_order_quantity(101, 100, 50) == 0
    assert calculate_days_of_stock(30, 5) == pytest.approx(6)
    assert calculate_days_of_stock(30, 0) is None
    assert classify_inventory_status(0, 25, 20, 70) == "Out of Stock"
    assert classify_inventory_status(8, 20, 20, 70) == "Reorder Required"
    assert classify_inventory_status(30, 30, 20, 70) == "Healthy Stock"
    assert classify_inventory_status(90, 90, 20, 70) == "Overstock"


def test_zero_demand_and_zero_stock_are_json_safe():
    daily = _historical_sales(120, demand_fn=lambda _: 0)
    result = optimize_inventory(
        product_id="P001",
        store_id="S001",
        current_stock=0,
        lead_time_days=4,
        ordering_cost=25,
        annual_holding_cost_per_unit=1.5,
        service_level=0.90,
        daily_sales=daily,
        model=FixedDemandModel(0),
    )

    assert result["historical_daily_demand_std_dev"] == 0
    assert result["estimated_annual_demand"] == 0
    assert result["safety_stock"] == 0
    assert result["eoq"] == 0
    assert result["days_of_stock_remaining"] is None
    assert result["stock_status"] == "Out of Stock"
    assert result["recommended_order_quantity"] == 0
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"ordering_cost": 0}, "ordering_cost must be greater than zero"),
        (
            {"annual_holding_cost_per_unit": -1},
            "annual_holding_cost_per_unit must be greater than zero",
        ),
        ({"lead_time_days": 0}, "lead_time_days must be between 1 and 365"),
        ({"lead_time_days": 1.5}, "lead_time_days must be a whole number"),
        ({"current_stock": -1}, "current_stock must be at least 0"),
        ({"service_level": 0.92}, "service_level must be one of"),
    ],
)
def test_inventory_optimizer_rejects_invalid_inputs(kwargs, message):
    parameters = {
        "product_id": "P001",
        "store_id": "S001",
        "current_stock": 20,
        "lead_time_days": 4,
        "ordering_cost": 25,
        "annual_holding_cost_per_unit": 1.5,
        "service_level": 0.95,
        "daily_sales": _historical_sales(),
        "model": FixedDemandModel(10),
    }
    parameters.update(kwargs)

    with pytest.raises(ValueError, match=message):
        optimize_inventory(**parameters)


def test_inventory_uses_model_forecast_for_exact_lead_time_and_promotions():
    daily = _historical_sales(120)
    cutoff = daily["Date"].max()
    promo_date = (cutoff + pd.Timedelta(1, unit="D")).strftime("%Y-%m-%d")
    result = optimize_inventory(
        product_id="P001",
        store_id="S001",
        current_stock=30,
        lead_time_days=4,
        ordering_cost=25,
        annual_holding_cost_per_unit=1.5,
        service_level=0.95,
        daily_sales=daily,
        model=FixedDemandModel(10),
        future_promotions={promo_date: True},
    )

    assert len(result["forecasted_daily_demand"]) == 4
    assert result["forecast_start_date"] == promo_date
    assert result["forecasted_demand_during_lead_time"] == 40
    assert result["forecasted_daily_demand"][0]["promotion"] is True
    assert result["historical_reference_date"] == cutoff.strftime("%Y-%m-%d")


def test_inventory_rejects_unknown_pair_and_insufficient_history():
    with pytest.raises(ValueError, match="Unknown product-store combination"):
        optimize_inventory(
            product_id="P999",
            store_id="S001",
            current_stock=0,
            lead_time_days=4,
            ordering_cost=25,
            annual_holding_cost_per_unit=1.5,
            service_level=0.95,
            daily_sales=_historical_sales(),
            model=FixedDemandModel(10),
        )
    with pytest.raises(ValueError, match="less than 90 calendar days"):
        optimize_inventory(
            product_id="P001",
            store_id="S001",
            current_stock=0,
            lead_time_days=4,
            ordering_cost=25,
            annual_holding_cost_per_unit=1.5,
            service_level=0.95,
            daily_sales=_historical_sales(30),
            model=FixedDemandModel(10),
        )


def test_real_model_inventory_integration_persists_recommendation(tmp_path):
    database_path = tmp_path / "integration.sqlite3"
    daily = pd.read_csv(DEFAULT_SALES_PATH, parse_dates=["Date"])
    counts = initialize_database(
        data_path=DEFAULT_SALES_PATH,
        db_path=database_path,
    )
    product_id, store_id = "P001", "S001"
    inventory = get_inventory_record(product_id, store_id, database_path)
    parameters = get_inventory_parameters(product_id, store_id, database_path)
    assert inventory is not None
    assert parameters is not None

    model = load_model(MODEL_PATH)
    result = optimize_inventory(
        product_id=product_id,
        store_id=store_id,
        current_stock=inventory["on_hand_stock"],
        on_order_stock=inventory["on_order_stock"],
        backorders=inventory["backorders"],
        lead_time_days=inventory["lead_time_days"],
        ordering_cost=inventory["ordering_cost"],
        annual_holding_cost_per_unit=inventory["annual_holding_cost_per_unit"],
        service_level=parameters["service_level"],
        demand_history_window_days=parameters["demand_history_window_days"],
        daily_sales=daily,
        model=model,
    )
    result["inventory_source"] = inventory["inventory_source"]
    result["sales_cutoff_date"] = inventory["sales_cutoff_date"]
    recommendation_id = save_recommendation(result, database_path)
    history = get_recommendation_history(product_id, store_id, db_path=database_path)

    assert counts["products"] == 10
    assert counts["stores"] == 5
    assert counts["inventory"] == 50
    assert len(result["forecasted_daily_demand"]) == inventory["lead_time_days"]
    assert result["historical_reference_date"] == "2025-12-31"
    assert result["forecast_start_date"] == "2026-01-01"
    assert recommendation_id > 0
    assert len(history) == 1
    assert history[0]["recommendation"]["sales_cutoff_date"] == "2025-12-31"

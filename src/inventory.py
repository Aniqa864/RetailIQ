"""Inventory safety-stock, reorder, EOQ, and replenishment calculations."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Mapping

import numpy as np
import pandas as pd

from src.forecasting import forecast_demand

SERVICE_LEVEL_Z = {0.90: 1.2816, 0.95: 1.6449, 0.99: 2.3263}
DEFAULT_DEMAND_HISTORY_WINDOW_DAYS = 90
MAX_LEAD_TIME_DAYS = 365
MAX_DEMAND_HISTORY_WINDOW_DAYS = 3650
DAYS_PER_YEAR = 365


def calculate_safety_stock(
    daily_demand_std_dev: float, lead_time_days: int, service_level: float
) -> float:
    sigma = _finite_number(daily_demand_std_dev, "daily_demand_std_dev")
    if sigma < 0:
        raise ValueError("daily_demand_std_dev cannot be negative")
    lead = _whole_number(lead_time_days, "lead_time_days", minimum=1, maximum=365)
    z_score = _service_level_z(service_level)
    return z_score * sigma * math.sqrt(lead)


def calculate_reorder_point(
    forecasted_lead_time_demand: float, safety_stock: float
) -> float:
    demand = _finite_number(
        forecasted_lead_time_demand, "forecasted_lead_time_demand"
    )
    buffer = _finite_number(safety_stock, "safety_stock")
    if demand < 0 or buffer < 0:
        raise ValueError("Forecasted demand and safety stock cannot be negative")
    return demand + buffer


def calculate_eoq(
    annual_demand: float,
    ordering_cost: float,
    annual_holding_cost_per_unit: float,
) -> float:
    demand = _finite_number(annual_demand, "annual_demand")
    order_cost = _positive_number(ordering_cost, "ordering_cost")
    holding_cost = _positive_number(
        annual_holding_cost_per_unit, "annual_holding_cost_per_unit"
    )
    if demand < 0:
        raise ValueError("annual_demand cannot be negative")
    if demand == 0:
        return 0.0
    return math.sqrt((2.0 * demand * order_cost) / holding_cost)


def calculate_inventory_position(
    on_hand_stock: int, on_order_stock: int = 0, backorders: int = 0
) -> int:
    on_hand = _whole_number(on_hand_stock, "on_hand_stock", minimum=0)
    on_order = _whole_number(on_order_stock, "on_order_stock", minimum=0)
    backordered = _whole_number(backorders, "backorders", minimum=0)
    return on_hand + on_order - backordered


def calculate_days_of_stock(
    on_hand_stock: int, forecasted_average_daily_demand: float
) -> float | None:
    on_hand = _whole_number(on_hand_stock, "on_hand_stock", minimum=0)
    average_demand = _finite_number(
        forecasted_average_daily_demand, "forecasted_average_daily_demand"
    )
    if average_demand < 0:
        raise ValueError("forecasted_average_daily_demand cannot be negative")
    if average_demand == 0:
        return None
    return on_hand / average_demand


def calculate_recommended_order_quantity(
    inventory_position: int, reorder_point: float, eoq: float
) -> int:
    position = _finite_number(inventory_position, "inventory_position")
    reorder = _finite_number(reorder_point, "reorder_point")
    order_quantity = _finite_number(eoq, "eoq")
    if reorder < 0 or order_quantity < 0:
        raise ValueError("reorder_point and eoq cannot be negative")
    if position > reorder:
        return 0
    order_up_to_level = reorder + order_quantity
    needed_to_reach_target = order_up_to_level - position
    return int(math.ceil(max(order_quantity, needed_to_reach_target, 0.0) - 1e-12))


def classify_inventory_status(
    on_hand_stock: int,
    inventory_position: int,
    reorder_point: float,
    order_up_to_level: float,
) -> str:
    on_hand = _whole_number(on_hand_stock, "on_hand_stock", minimum=0)
    position = _finite_number(inventory_position, "inventory_position")
    reorder = _finite_number(reorder_point, "reorder_point")
    target = _finite_number(order_up_to_level, "order_up_to_level")
    if reorder < 0 or target < reorder:
        raise ValueError("Invalid reorder point or order-up-to level")
    if on_hand == 0:
        return "Out of Stock"
    if position <= reorder:
        return "Reorder Required"
    if position > target:
        return "Overstock"
    return "Healthy Stock"


def optimize_inventory(
    product_id: str,
    store_id: str,
    *,
    current_stock: int,
    lead_time_days: int,
    ordering_cost: float,
    annual_holding_cost_per_unit: float,
    service_level: float,
    daily_sales: pd.DataFrame,
    model: Any,
    on_order_stock: int = 0,
    backorders: int = 0,
    demand_history_window_days: int = DEFAULT_DEMAND_HISTORY_WINDOW_DAYS,
    future_promotions: Mapping[Any, Any] | None = None,
) -> dict[str, Any]:
    """Optimize one existing pair using its observed history and saved model.

    Demand variability and annual demand use the latest 90 calendar days by
    default. Missing dates in that window are treated as zero-demand days.
    """
    product = _identifier(product_id, "product_id")
    store = _identifier(store_id, "store_id")
    on_hand = _whole_number(current_stock, "current_stock", minimum=0)
    on_order = _whole_number(on_order_stock, "on_order_stock", minimum=0)
    backordered = _whole_number(backorders, "backorders", minimum=0)
    lead = _whole_number(
        lead_time_days,
        "lead_time_days",
        minimum=1,
        maximum=MAX_LEAD_TIME_DAYS,
    )
    order_cost = _positive_number(ordering_cost, "ordering_cost")
    holding_cost = _positive_number(
        annual_holding_cost_per_unit, "annual_holding_cost_per_unit"
    )
    z_score = _service_level_z(service_level)
    window = _whole_number(
        demand_history_window_days,
        "demand_history_window_days",
        minimum=2,
        maximum=MAX_DEMAND_HISTORY_WINDOW_DAYS,
    )
    if daily_sales.empty:
        raise ValueError("Historical sales data is empty")
    required = {"Date", "Store_ID", "Product_ID", "Units_Sold"}
    missing = sorted(required.difference(daily_sales.columns))
    if missing:
        raise ValueError("Historical sales is missing columns: " + ", ".join(missing))

    history = daily_sales.loc[:, list(required)].copy()
    history["Date"] = pd.to_datetime(history["Date"], errors="coerce")
    if history["Date"].isna().any():
        raise ValueError("Historical sales contains invalid dates")
    history["Date"] = history["Date"].dt.normalize()
    history["Store_ID"] = history["Store_ID"].astype(str).str.strip()
    history["Product_ID"] = history["Product_ID"].astype(str).str.strip()
    series = history.loc[
        (history["Store_ID"] == store) & (history["Product_ID"] == product)
    ].copy()
    if series.empty:
        raise ValueError(f"Unknown product-store combination: {product}/{store}")

    series["Units_Sold"] = pd.to_numeric(series["Units_Sold"], errors="coerce")
    if (
        series["Units_Sold"].isna().any()
        or not np.isfinite(series["Units_Sold"].to_numpy(dtype=float)).all()
        or series["Units_Sold"].lt(0).any()
    ):
        raise ValueError("Historical demand must be finite and non-negative")
    cutoff_date = history["Date"].max()
    window_start = cutoff_date - pd.Timedelta(window - 1, unit="D")
    if series["Date"].min() > window_start:
        raise ValueError(
            f"{product}/{store} has less than {window} calendar days of history"
        )
    daily_demand = (
        series.groupby("Date")["Units_Sold"]
        .sum()
        .reindex(pd.date_range(window_start, cutoff_date, freq="D"), fill_value=0.0)
        .to_numpy(dtype=float)
    )
    historical_mean = float(daily_demand.mean())
    sigma = float(daily_demand.std(ddof=1))
    annual_demand = historical_mean * DAYS_PER_YEAR

    forecast_start_date = cutoff_date + pd.Timedelta(1, unit="D")
    forecast = forecast_demand(
        model=model,
        history=daily_sales,
        product_id=product,
        store_id=store,
        horizon=lead,
        start_date=forecast_start_date,
        future_promotions=future_promotions,
    )
    forecast_values = forecast["Forecast_Units"].to_numpy(dtype=float)
    if len(forecast_values) != lead or not np.isfinite(forecast_values).all():
        raise ValueError("Model returned invalid lead-time forecasts")
    forecast_lead_demand = float(forecast_values.sum())
    average_forecast_demand = forecast_lead_demand / lead

    safety_stock = calculate_safety_stock(sigma, lead, service_level)
    reorder_point = calculate_reorder_point(forecast_lead_demand, safety_stock)
    eoq = calculate_eoq(annual_demand, order_cost, holding_cost)
    position = calculate_inventory_position(on_hand, on_order, backordered)
    order_up_to_level = reorder_point + eoq
    recommended_quantity = calculate_recommended_order_quantity(
        position, reorder_point, eoq
    )
    stock_status = classify_inventory_status(
        on_hand, position, reorder_point, order_up_to_level
    )
    days_of_stock = calculate_days_of_stock(on_hand, average_forecast_demand)

    explanation = _recommendation_explanation(
        stock_status,
        position,
        reorder_point,
        order_up_to_level,
        recommended_quantity,
        eoq,
        average_forecast_demand,
    )
    return {
        "product_id": product,
        "store_id": store,
        "current_stock": on_hand,
        "on_order_stock": on_order,
        "backorders": backordered,
        "lead_time_days": lead,
        "ordering_cost": order_cost,
        "annual_holding_cost_per_unit": holding_cost,
        "service_level": float(service_level),
        "z_score": z_score,
        "demand_history_window_days": window,
        "historical_window_start_date": window_start.strftime("%Y-%m-%d"),
        "historical_reference_date": cutoff_date.strftime("%Y-%m-%d"),
        "forecast_start_date": forecast_start_date.strftime("%Y-%m-%d"),
        "forecasted_daily_demand": [
            {
                "date": row.Date.strftime("%Y-%m-%d"),
                "units": float(row.Forecast_Units),
                "promotion": bool(row.Promotion),
            }
            for row in forecast.itertuples(index=False)
        ],
        "historical_average_daily_demand": historical_mean,
        "historical_daily_demand_std_dev": sigma,
        "estimated_annual_demand": annual_demand,
        "forecasted_demand_during_lead_time": forecast_lead_demand,
        "forecasted_average_daily_demand": average_forecast_demand,
        "safety_stock": safety_stock,
        "reorder_point": reorder_point,
        "eoq": eoq,
        "order_up_to_level": order_up_to_level,
        "inventory_position": position,
        "days_of_stock_remaining": days_of_stock,
        "stock_status": stock_status,
        "recommended_order_quantity": recommended_quantity,
        "recommendation_explanation": explanation,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
    }


def _recommendation_explanation(
    status: str,
    inventory_position: int,
    reorder_point: float,
    target_level: float,
    order_quantity: int,
    eoq: float,
    average_demand: float,
) -> str:
    if status == "Out of Stock":
        if order_quantity:
            return (
                f"On-hand stock is zero and inventory position ({inventory_position}) "
                f"is at or below the reorder point ({reorder_point:.2f}); order "
                f"{order_quantity} units to cover the shortage and replenish toward "
                f"the {target_level:.2f}-unit target."
            )
        if inventory_position > reorder_point:
            return (
                "On-hand stock is zero, but inventory position is above the reorder "
                "point; no additional order is recommended."
            )
        if average_demand == 0:
            return (
                "On-hand stock is zero and forecast demand is zero; no replenishment "
                "is recommended."
            )
        return (
            "On-hand stock is zero, but no positive order quantity results from the "
            "current order-up-to level and EOQ."
        )
    if status == "Reorder Required":
        return (
            f"Inventory position ({inventory_position}) is at or below the reorder "
            f"point ({reorder_point:.2f}); recommend {order_quantity} units "
            f"(EOQ {eoq:.2f}, target {target_level:.2f})."
        )
    if status == "Overstock":
        return (
            f"Inventory position ({inventory_position}) exceeds the configured "
            f"order-up-to target ({target_level:.2f}); no replenishment is required."
        )
    if average_demand == 0:
        return "Inventory is above the reorder point and forecast demand is zero; no order is required."
    return (
        f"Inventory position ({inventory_position}) is above the reorder point "
        f"({reorder_point:.2f}) and at or below the target ({target_level:.2f}); "
        "no replenishment is currently required."
    )


def _identifier(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value.strip()


def _whole_number(
    value: Any,
    name: str,
    minimum: int,
    maximum: int | None = None,
) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a whole number")
    try:
        numeric = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name} must be a whole number") from error
    if not math.isfinite(numeric) or not numeric.is_integer():
        raise ValueError(f"{name} must be a whole number")
    integer = int(numeric)
    if integer < minimum or (maximum is not None and integer > maximum):
        limit = f"between {minimum} and {maximum}" if maximum else f"at least {minimum}"
        raise ValueError(f"{name} must be {limit}")
    return integer


def _finite_number(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite number")
    try:
        numeric = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name} must be a finite number") from error
    if not math.isfinite(numeric):
        raise ValueError(f"{name} must be a finite number")
    return numeric


def _positive_number(value: Any, name: str) -> float:
    numeric = _finite_number(value, name)
    if numeric <= 0:
        raise ValueError(f"{name} must be greater than zero")
    return numeric


def _service_level_z(service_level: float) -> float:
    level = _finite_number(service_level, "service_level")
    for supported, z_score in SERVICE_LEVEL_Z.items():
        if math.isclose(level, supported, rel_tol=0.0, abs_tol=1e-9):
            return z_score
    allowed = ", ".join(f"{level:.0%}" for level in SERVICE_LEVEL_Z)
    raise ValueError(f"service_level must be one of: {allowed}")

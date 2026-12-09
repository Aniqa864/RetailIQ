"""Validated JSON and CSV endpoints for RetailIQ."""

from __future__ import annotations

import json
import logging
import math
import sqlite3
import time
from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

import numpy as np
import pandas as pd
from flask import (
    Blueprint,
    current_app,
    jsonify,
    request,
    send_file,
    send_from_directory,
)

from src import database
from src.forecasting import forecast_demand
from src.inventory import optimize_inventory

api_blueprint = Blueprint("api", __name__, url_prefix="/api")
logger = logging.getLogger(__name__)
BULK_OPTIMIZATION_TTL_SECONDS = 3600


class ApiError(Exception):
    """An expected API error with a stable response code and HTTP status."""

    def __init__(self, message: str, status: int = 400, code: str = "invalid_request"):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def _state() -> dict[str, Any]:
    return current_app.extensions["retailiq"]


def _bulk_optimization_runs() -> dict[str, dict[str, Any]]:
    state = _state()
    runs = state.setdefault("bulk_optimization_runs", {})
    now = time.monotonic()
    expired = [
        batch_id
        for batch_id, run in runs.items()
        if now - run["created_at"] > BULK_OPTIMIZATION_TTL_SECONDS
    ]
    for batch_id in expired:
        runs.pop(batch_id, None)
    return runs


def _pending_bulk_optimization(batch_id: str) -> dict[str, Any]:
    run = _bulk_optimization_runs().get(batch_id)
    if run is None:
        raise ApiError(
            "The bulk optimization batch is missing or expired. Start it again.",
            404,
            "bulk_optimization_not_found",
        )
    return run


def _success(data: Any, status: int = 200):
    return jsonify({"success": True, "data": _json_safe(data)}), status


def _failure(message: str, status: int, code: str):
    return jsonify(
        {
            "success": False,
            "error": {"code": code, "message": message},
        }
    ), status


@api_blueprint.errorhandler(ApiError)
def handle_api_error(error: ApiError):
    return _failure(error.message, error.status, error.code)


@api_blueprint.errorhandler(Exception)
def handle_unexpected_api_error(error: Exception):
    if isinstance(error, sqlite3.Error):
        logger.exception("RetailIQ database operation failed")
        return _failure("The inventory database could not complete the request.", 503, "database_unavailable")
    logger.exception("Unexpected RetailIQ API error")
    return _failure("The server could not complete the request.", 500, "internal_error")


def _database_path() -> Path:
    return _state()["database_path"]


def _require_database() -> Path:
    path = _database_path()
    if not path.is_file():
        raise ApiError(
            "The inventory database is unavailable. Initialize it with `python -m src.database`.",
            503,
            "database_unavailable",
        )
    return path


def _require_daily_data() -> pd.DataFrame:
    state = _state()
    frame = state["daily_data"]
    if frame is None:
        raise ApiError(
            "Historical sales data is unavailable. Check the server logs and restore the processed dataset.",
            503,
            "sales_data_unavailable",
        )
    return frame


def _require_model() -> dict[str, Any]:
    state = _state()
    model = state["model"]
    if model is None:
        raise ApiError(
            "The saved forecasting model is unavailable. Check the server logs and restore the model artifact.",
            503,
            "model_unavailable",
        )
    return model


def _require_metrics() -> dict[str, Any]:
    state = _state()
    metrics = state["metrics"]
    if metrics is None:
        raise ApiError(
            "Saved model evaluation metrics are unavailable. Check the server logs and restore the metrics artifact.",
            503,
            "metrics_unavailable",
        )
    return metrics


def _request_body() -> dict[str, Any]:
    if not request.is_json:
        raise ApiError("Request body must use application/json.")
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ApiError("Request body must be a JSON object.")
    return body


def _required_string(values: dict[str, Any], key: str) -> str:
    raw = values.get(key)
    if not isinstance(raw, str) or not raw.strip():
        raise ApiError(f"{key} must be a non-empty string.")
    return raw.strip()


def _optional_date(raw: str | None, name: str) -> pd.Timestamp | None:
    if raw is None or raw == "":
        return None
    parsed = pd.to_datetime(raw, format="%Y-%m-%d", errors="coerce")
    if pd.isna(parsed):
        raise ApiError(f"{name} must use YYYY-MM-DD format.")
    return pd.Timestamp(parsed).normalize()


def _integer(
    raw: Any,
    name: str,
    *,
    minimum: int,
    maximum: int | None = None,
) -> int:
    if isinstance(raw, bool):
        raise ApiError(f"{name} must be a whole number.")
    try:
        number = float(raw)
    except (TypeError, ValueError) as error:
        raise ApiError(f"{name} must be a whole number.") from error
    if not math.isfinite(number) or not number.is_integer():
        raise ApiError(f"{name} must be a whole number.")
    value = int(number)
    if value < minimum or (maximum is not None and value > maximum):
        upper = f" and at most {maximum}" if maximum is not None else ""
        raise ApiError(f"{name} must be at least {minimum}{upper}.")
    return value


def _validate_pair(product_id: str, store_id: str, db_path: Path) -> None:
    if database.get_inventory_record(product_id, store_id, db_path) is None:
        raise ApiError(
            f"No inventory record exists for product {product_id} at store {store_id}.",
            404,
            "product_store_not_found",
        )


def _cached(key: str, producer: Callable[[], Any]) -> Any:
    cache = _state()["cache"]
    now = pd.Timestamp.now().timestamp()
    cached = cache.get(key)
    if cached is not None and cached[0] > now:
        return cached[1]
    value = producer()
    cache[key] = (
        now + max(0, int(current_app.config["CACHE_TTL_SECONDS"])),
        value,
    )
    return value


def _invalidate_cache() -> None:
    _state()["cache"].clear()


def _json_safe(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (pd.Timestamp, date)):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if pd.isna(value) if not isinstance(value, (str, bool, int, float)) else False:
        return None
    return value


def _records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    return [_json_safe(record) for record in frame.to_dict(orient="records")]


def _inventory_entries(db_path: Path) -> list[dict[str, Any]]:
    rows = database.get_inventory(db_path=db_path)
    history = database.get_recommendation_history(limit=10000, db_path=db_path)
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for saved in history:
        key = (saved["product_id"], saved["store_id"])
        if key not in latest:
            latest[key] = saved

    entries: list[dict[str, Any]] = []
    for row in rows:
        pair = (row["product_id"], row["store_id"])
        position = (
            row["on_hand_stock"] + row["on_order_stock"] - row["backorders"]
        )
        saved = latest.get(pair)
        result = saved.get("recommendation") if saved else None
        fresh = bool(
            result
            and result.get("historical_reference_date") == row["sales_cutoff_date"]
            and result.get("current_stock") == row["on_hand_stock"]
            and result.get("on_order_stock") == row["on_order_stock"]
            and result.get("backorders") == row["backorders"]
            and result.get("lead_time_days") == row["lead_time_days"]
            and math.isclose(
                float(result.get("ordering_cost", -1)),
                float(row["ordering_cost"]),
                rel_tol=0,
                abs_tol=1e-9,
            )
            and math.isclose(
                float(result.get("annual_holding_cost_per_unit", -1)),
                float(row["annual_holding_cost_per_unit"]),
                rel_tol=0,
                abs_tol=1e-9,
            )
            and result.get("service_level") == row["service_level"]
            and result.get("demand_history_window_days")
            == row["demand_history_window_days"]
        )
        status = (
            result["stock_status"]
            if fresh
            else ("Out of Stock" if row["on_hand_stock"] == 0 else "Not evaluated")
        )
        entries.append(
            {
                **row,
                "inventory_position": position,
                "stock_status": status,
                "reorder_point": result.get("reorder_point") if fresh else None,
                "days_of_stock_remaining": (
                    result.get("days_of_stock_remaining") if fresh else None
                ),
                "recommended_order_quantity": (
                    result.get("recommended_order_quantity") if fresh else None
                ),
                "recommendation_explanation": (
                    result.get("recommendation_explanation")
                    if fresh
                    else (
                        "On-hand stock is zero."
                        if row["on_hand_stock"] == 0
                        else "No recommendation has been saved for the current inventory settings."
                    )
                ),
                "recommendation_generated_at": (
                    saved["created_at"] if fresh and saved else None
                ),
                "recommendation_is_current": fresh,
            }
        )
    return entries


def _inventory_summary(entries: list[dict[str, Any]]) -> dict[str, Any]:
    statuses = {
        "Out of Stock": 0,
        "Reorder Required": 0,
        "Healthy Stock": 0,
        "Overstock": 0,
        "Not evaluated": 0,
    }
    for record in entries:
        statuses[record["stock_status"]] = statuses.get(record["stock_status"], 0) + 1
    return {
        "total_pairs": len(entries),
        "total_on_hand_units": sum(row["on_hand_stock"] for row in entries),
        "stock_status_counts": statuses,
        "evaluated_pairs": len(entries) - statuses["Not evaluated"],
    }


def _filtered_sales_frame(args: Any) -> pd.DataFrame:
    daily = _require_daily_data()
    filtered = daily.copy()
    start = _optional_date(args.get("start_date"), "start_date")
    end = _optional_date(args.get("end_date"), "end_date")
    if start is not None and end is not None and start > end:
        raise ApiError("start_date must be on or before end_date.")
    if start is not None:
        filtered = filtered.loc[filtered["Date"] >= start]
    if end is not None:
        filtered = filtered.loc[filtered["Date"] <= end]

    product = args.get("product_id")
    if product:
        product = product.strip()
        if product not in set(daily["Product_ID"].astype(str)):
            raise ApiError(f"Unknown product_id: {product}.", 404, "product_not_found")
        filtered = filtered.loc[filtered["Product_ID"].astype(str) == product]
    store = args.get("store_id")
    if store:
        store = store.strip()
        if store not in set(daily["Store_ID"].astype(str)):
            raise ApiError(f"Unknown store_id: {store}.", 404, "store_not_found")
        filtered = filtered.loc[filtered["Store_ID"].astype(str) == store]
    category = args.get("category")
    if category:
        if category not in set(daily["Category"].astype(str)):
            raise ApiError(f"Unknown category: {category}.", 404, "category_not_found")
        filtered = filtered.loc[filtered["Category"].astype(str) == category]
    result = filtered.copy()
    result["Revenue"] = result["Units_Sold"] * result["Unit_Price"]
    return result.sort_values(["Date", "Store_ID", "Product_ID"], ignore_index=True)


def _date_sales(frame: pd.DataFrame, frequency: str) -> list[dict[str, Any]]:
    if frame.empty:
        return []
    grouped = (
        frame.set_index("Date")
        .groupby(pd.Grouper(freq=frequency))
        .agg(Units_Sold=("Units_Sold", "sum"), Revenue=("Revenue", "sum"))
        .reset_index()
        .dropna(subset=["Date"])
        .sort_values("Date")
    )
    return _records(grouped)


@api_blueprint.get("/health")
def health():
    state = _state()
    database_available = False
    db_path = _database_path()
    if db_path.is_file():
        try:
            products = database.get_products(db_path)
            database_available = bool(products)
        except sqlite3.Error:
            logger.exception("RetailIQ health check could not read the inventory database")
    daily = state["daily_data"]
    cutoff = None if daily is None else daily["Date"].max()
    components = {
        "database": {
            "available": database_available,
        },
        "historical_sales": {
            "available": daily is not None,
            "rows": 0 if daily is None else int(len(daily)),
            "cutoff_date": cutoff,
        },
        "model": {
            "available": state["model"] is not None,
            "type": (
                state["model"].get("metadata", {}).get("model_type")
                if state["model"] is not None
                else None
            ),
        },
        "metrics": {
            "available": state["metrics"] is not None,
        },
    }
    overall = "healthy" if all(
        component["available"] for component in components.values()
    ) else "degraded"
    return _success({"status": overall, "components": components})


@api_blueprint.get("/products")
def products():
    return _success(database.get_products(_require_database()))


@api_blueprint.get("/stores")
def stores():
    return _success(database.get_stores(_require_database()))


@api_blueprint.get("/overview")
def overview():
    db_path = _require_database()

    def build() -> dict[str, Any]:
        daily = _require_daily_data()
        sales = daily.copy()
        sales["Revenue"] = sales["Units_Sold"] * sales["Unit_Price"]
        entries = _inventory_entries(db_path)
        summary = _inventory_summary(entries)
        alerts = [
            {
                "product_id": row["product_id"],
                "product_name": row["product_name"],
                "store_id": row["store_id"],
                "on_hand_stock": row["on_hand_stock"],
                "stock_status": row["stock_status"],
                "reorder_point": row["reorder_point"],
                "explanation": row["recommendation_explanation"],
            }
            for row in entries
            if row["stock_status"] in {"Out of Stock", "Reorder Required"}
        ]
        top_products = (
            sales.groupby(["Product_ID", "Product_Name"], as_index=False)
            .agg(Units_Sold=("Units_Sold", "sum"), Revenue=("Revenue", "sum"))
            .sort_values("Revenue", ascending=False)
            .head(8)
        )
        top_categories = (
            sales.groupby("Category", as_index=False)
            .agg(Units_Sold=("Units_Sold", "sum"), Revenue=("Revenue", "sum"))
            .sort_values("Revenue", ascending=False)
        )
        top_stores = (
            sales.groupby("Store_ID", as_index=False)
            .agg(Units_Sold=("Units_Sold", "sum"), Revenue=("Revenue", "sum"))
            .sort_values("Revenue", ascending=False)
        )
        products_count = len(database.get_products(db_path))
        stores_count = len(database.get_stores(db_path))
        cutoff = sales["Date"].max()
        return {
            "historical_reference_date": cutoff,
            "historical_start_date": sales["Date"].min(),
            "source_label": (
                "Synthetic demonstration data"
                if entries
                and "synthetic" in str(entries[0].get("inventory_source", "")).lower()
                else "Historical sales snapshot"
            ),
            "kpis": {
                "total_revenue": float(sales["Revenue"].sum()),
                "total_units_sold": float(sales["Units_Sold"].sum()),
                "average_daily_revenue": float(
                    sales.groupby("Date")["Revenue"].sum().mean()
                ),
                "products": products_count,
                "stores": stores_count,
            },
            "inventory": summary,
            "low_stock_alerts": alerts[:12],
            "monthly_sales": _date_sales(sales, "MS")[-24:],
            "top_products": _records(top_products),
            "revenue_by_category": _records(top_categories),
            "revenue_by_store": _records(top_stores),
            "recommendations_not_evaluated": summary["stock_status_counts"][
                "Not evaluated"
            ],
        }

    return _success(_cached("overview", build))


@api_blueprint.get("/analytics")
def analytics():
    filtered = _filtered_sales_frame(request.args)
    if filtered.empty:
        summary = {
            "rows": 0,
            "total_revenue": 0.0,
            "total_units_sold": 0.0,
            "average_daily_revenue": 0.0,
            "average_daily_units": 0.0,
            "start_date": None,
            "end_date": None,
        }
        return _success(
            {
                "summary": summary,
                "daily_sales": [],
                "monthly_sales": [],
                "revenue_by_product": [],
                "revenue_by_store": [],
                "revenue_by_category": [],
                "promotion_comparison": [],
                "filters": {
                    "categories": sorted(
                        _require_daily_data()["Category"].astype(str).unique()
                    )
                },
            }
        )
    daily_group = filtered.groupby("Date", as_index=False).agg(
        Units_Sold=("Units_Sold", "sum"), Revenue=("Revenue", "sum")
    )
    products = (
        filtered.groupby(["Product_ID", "Product_Name", "Category"], as_index=False)
        .agg(Units_Sold=("Units_Sold", "sum"), Revenue=("Revenue", "sum"))
        .sort_values("Revenue", ascending=False)
        .head(12)
    )
    stores_frame = (
        filtered.groupby("Store_ID", as_index=False)
        .agg(Units_Sold=("Units_Sold", "sum"), Revenue=("Revenue", "sum"))
        .sort_values("Revenue", ascending=False)
    )
    categories = (
        filtered.groupby("Category", as_index=False)
        .agg(Units_Sold=("Units_Sold", "sum"), Revenue=("Revenue", "sum"))
        .sort_values("Revenue", ascending=False)
    )
    promotions = filtered.copy()
    promotions["Promotion"] = promotions["Promotion"].astype(bool)
    promotion_summary = (
        promotions.groupby("Promotion", as_index=False)
        .agg(
            Observations=("Units_Sold", "size"),
            Units_Sold=("Units_Sold", "sum"),
            Revenue=("Revenue", "sum"),
            Average_Units_Per_Product_Store_Day=("Units_Sold", "mean"),
        )
        .sort_values("Promotion")
    )
    summary = {
        "rows": int(len(filtered)),
        "total_revenue": float(filtered["Revenue"].sum()),
        "total_units_sold": float(filtered["Units_Sold"].sum()),
        "average_daily_revenue": float(daily_group["Revenue"].mean()),
        "average_daily_units": float(daily_group["Units_Sold"].mean()),
        "start_date": filtered["Date"].min(),
        "end_date": filtered["Date"].max(),
    }
    daily_rows = _records(daily_group)
    return _success(
        {
            "summary": summary,
            "daily_sales": daily_rows,
            "monthly_sales": _date_sales(filtered, "MS"),
            "revenue_by_product": _records(products),
            "revenue_by_store": _records(stores_frame),
            "revenue_by_category": _records(categories),
            "promotion_comparison": _records(promotion_summary),
            "filters": {
                "start_date": summary["start_date"],
                "end_date": summary["end_date"],
                "categories": sorted(
                    _require_daily_data()["Category"].astype(str).unique()
                ),
            },
        }
    )


@api_blueprint.get("/analytics/export")
def export_analytics():
    filtered = _filtered_sales_frame(request.args)
    payload = filtered.to_csv(index=False, date_format="%Y-%m-%d").encode("utf-8")
    return send_file(
        BytesIO(payload),
        mimetype="text/csv",
        as_attachment=True,
        download_name="retailiq_filtered_sales.csv",
    )


@api_blueprint.get("/sales-history")
def sales_history():
    product = request.args.get("product_id", "").strip()
    store = request.args.get("store_id", "").strip()
    if not product or not store:
        raise ApiError("product_id and store_id are required.")
    daily = _require_daily_data()
    series = daily.loc[
        (daily["Product_ID"].astype(str) == product)
        & (daily["Store_ID"].astype(str) == store)
    ].copy()
    if series.empty:
        raise ApiError(
            f"No historical sales exist for {product}/{store}.",
            404,
            "product_store_not_found",
        )
    start = _optional_date(request.args.get("start_date"), "start_date")
    end = _optional_date(request.args.get("end_date"), "end_date")
    if start is not None and end is not None and start > end:
        raise ApiError("start_date must be on or before end_date.")
    if start is not None:
        series = series.loc[series["Date"] >= start]
    if end is not None:
        series = series.loc[series["Date"] <= end]
    series["Revenue"] = series["Units_Sold"] * series["Unit_Price"]
    output = series.loc[
        :, ["Date", "Units_Sold", "Unit_Price", "Revenue", "Promotion"]
    ].sort_values("Date")
    return _success(
        {
            "product_id": product,
            "store_id": store,
            "historical_reference_date": daily["Date"].max(),
            "rows": _records(output),
        }
    )


@api_blueprint.post("/forecast")
def forecast():
    body = _request_body()
    product = _required_string(body, "product_id")
    store = _required_string(body, "store_id")
    horizon = _integer(body.get("horizon"), "horizon", minimum=1, maximum=30)
    if horizon not in {7, 14, 30}:
        raise ApiError("horizon must be one of 7, 14, or 30 days.")
    promotions = body.get("future_promotions")
    if promotions is not None and not isinstance(promotions, dict):
        raise ApiError("future_promotions must be a JSON object keyed by date.")
    db_path = _require_database()
    _validate_pair(product, store, db_path)
    model = _require_model()
    daily = _require_daily_data()
    pair_rows = daily.loc[
        (daily["Product_ID"].astype(str) == product)
        & (daily["Store_ID"].astype(str) == store)
    ]
    if pair_rows.empty:
        raise ApiError(
            f"No historical sales exist for {product}/{store}.",
            404,
            "product_store_not_found",
        )
    start = pd.Timestamp(daily["Date"].max()).normalize() + pd.Timedelta(
        1, unit="D"
    )
    promotions_key = json.dumps(promotions or {}, sort_keys=True, default=str)
    cache_key = f"forecast:{product}:{store}:{horizon}:{promotions_key}"

    def build() -> dict[str, Any]:
        prediction = forecast_demand(
            model=model,
            history=daily,
            product_id=product,
            store_id=store,
            horizon=horizon,
            start_date=start,
            future_promotions=promotions,
        )
        history_start = start - pd.Timedelta(90, unit="D")
        observed = pair_rows.loc[pair_rows["Date"] >= history_start].copy()
        observed["Revenue"] = observed["Units_Sold"] * observed["Unit_Price"]
        history_output = observed.loc[
            :, ["Date", "Units_Sold", "Revenue", "Promotion"]
        ].sort_values("Date")
        prediction_output = prediction.loc[
            :, ["Date", "Forecast_Units", "Promotion"]
        ]
        values = prediction["Forecast_Units"].to_numpy(dtype=float)
        return {
            "product_id": product,
            "store_id": store,
            "horizon_days": horizon,
            "historical_reference_date": daily["Date"].max(),
            "forecast_start_date": prediction["Date"].min(),
            "forecast_end_date": prediction["Date"].max(),
            "assumptions": {
                "future_promotions": "No promotions unless explicitly supplied.",
                "promotion_schedule_supplied": bool(promotions),
                "synthetic_demo_data": True,
            },
            "summary": {
                "total_forecast_units": float(values.sum()),
                "average_daily_forecast": float(values.mean()),
                "minimum_daily_forecast": float(values.min()),
                "maximum_daily_forecast": float(values.max()),
            },
            "historical_sales": _records(history_output),
            "forecast": _records(prediction_output),
        }

    try:
        result = _cached(cache_key, build)
    except ValueError as error:
        raise ApiError(str(error), 400, "forecast_error") from error
    return _success(result)


@api_blueprint.get("/inventory")
def inventory():
    db_path = _require_database()
    product = request.args.get("product_id")
    store = request.args.get("store_id")
    query = request.args.get("q", "").strip().casefold()
    status_filter = request.args.get("status", "").strip()
    entries = _inventory_entries(db_path)
    if product:
        known_products = {row["product_id"] for row in database.get_products(db_path)}
        if product.strip() not in known_products:
            raise ApiError(f"Unknown product_id: {product}.", 404, "product_not_found")
        entries = [row for row in entries if row["product_id"] == product.strip()]
    if store:
        known_stores = {row["store_id"] for row in database.get_stores(db_path)}
        if store.strip() not in known_stores:
            raise ApiError(f"Unknown store_id: {store}.", 404, "store_not_found")
        if not any(row["store_id"] == store.strip() for row in entries):
            return _success(
                {
                    "summary": _inventory_summary([]),
                    "inventory": [],
                    "filters": {"product_id": product, "store_id": store, "q": query},
                }
            )
        entries = [row for row in entries if row["store_id"] == store.strip()]
    if query:
        entries = [
            row
            for row in entries
            if query in row["product_id"].casefold()
            or query in row["product_name"].casefold()
            or query in row["store_id"].casefold()
        ]
    if status_filter:
        supported = {
            "Out of Stock",
            "Reorder Required",
            "Healthy Stock",
            "Overstock",
            "Not evaluated",
        }
        if status_filter not in supported:
            raise ApiError("Unsupported inventory status filter.")
        entries = [row for row in entries if row["stock_status"] == status_filter]
    return _success(
        {
            "summary": _inventory_summary(entries),
            "inventory": entries,
            "filters": {"product_id": product, "store_id": store, "q": query},
        }
    )


@api_blueprint.post("/inventory/update")
def update_inventory():
    body = _request_body()
    product = _required_string(body, "product_id")
    store = _required_string(body, "store_id")
    db_path = _require_database()
    _validate_pair(product, store, db_path)
    accepted = {
        "current_stock",
        "on_hand_stock",
        "on_order_stock",
        "backorders",
        "lead_time_days",
        "ordering_cost",
        "annual_holding_cost_per_unit",
        "service_level",
        "demand_history_window_days",
    }
    unknown = sorted(set(body).difference(accepted | {"product_id", "store_id"}))
    if unknown:
        raise ApiError("Unsupported update fields: " + ", ".join(unknown))
    if "current_stock" in body and "on_hand_stock" in body:
        raise ApiError("Use either current_stock or on_hand_stock, not both.")
    inventory_values: dict[str, Any] = {}
    if "current_stock" in body:
        inventory_values["on_hand_stock"] = body["current_stock"]
    for key in (
        "on_hand_stock",
        "on_order_stock",
        "backorders",
        "lead_time_days",
        "ordering_cost",
        "annual_holding_cost_per_unit",
    ):
        if key in body:
            inventory_values[key] = body[key]
    parameter_values: dict[str, Any] = {
        key: body[key]
        for key in ("service_level", "demand_history_window_days")
        if key in body
    }
    if not inventory_values and not parameter_values:
        raise ApiError("Provide at least one inventory or parameter field to update.")
    try:
        updated = database.update_inventory_settings(
            product,
            store,
            db_path=db_path,
            **inventory_values,
            **parameter_values,
        )
    except KeyError as error:
        raise ApiError(str(error), 404, "product_store_not_found") from error
    except ValueError as error:
        raise ApiError(str(error)) from error
    _invalidate_cache()
    return _success(updated)


@api_blueprint.post("/inventory/optimization-batches")
def start_inventory_optimization_batch():
    body = _request_body()
    if body:
        raise ApiError("Starting a bulk optimization batch takes an empty JSON object.")
    batch_id = uuid4().hex
    _bulk_optimization_runs()[batch_id] = {
        "created_at": time.monotonic(),
        "recommendations": {},
    }
    return _success({"batch_id": batch_id})


def _recommendation_matches_current_inventory(
    recommendation: dict[str, Any],
    record: dict[str, Any] | None,
    parameters: dict[str, Any] | None,
) -> bool:
    if record is None or parameters is None:
        return False
    integer_fields = {
        "current_stock": "on_hand_stock",
        "on_order_stock": "on_order_stock",
        "backorders": "backorders",
        "lead_time_days": "lead_time_days",
    }
    if any(
        recommendation.get(result_key) != record.get(record_key)
        for result_key, record_key in integer_fields.items()
    ):
        return False
    if recommendation.get("demand_history_window_days") != parameters.get(
        "demand_history_window_days"
    ):
        return False
    if recommendation.get("service_level") != parameters.get("service_level"):
        return False
    if recommendation.get("historical_reference_date") != record.get(
        "sales_cutoff_date"
    ):
        return False
    for result_key, record_key in (
        ("ordering_cost", "ordering_cost"),
        ("annual_holding_cost_per_unit", "annual_holding_cost_per_unit"),
    ):
        if not math.isclose(
            float(recommendation.get(result_key, -1)),
            float(record.get(record_key, -2)),
            rel_tol=0,
            abs_tol=1e-9,
        ):
            return False
    return True


@api_blueprint.post("/inventory/optimization-batches/complete")
def complete_inventory_optimization_batch():
    body = _request_body()
    batch_id = _required_string(body, "batch_id")
    should_save = body.get("save_recommendations")
    if not isinstance(should_save, bool):
        raise ApiError("save_recommendations must be a boolean.")
    unknown = sorted(set(body).difference({"batch_id", "save_recommendations"}))
    if unknown:
        raise ApiError("Unsupported batch completion fields: " + ", ".join(unknown))
    db_path = _require_database() if should_save else None
    runs = _bulk_optimization_runs()
    run = runs.get(batch_id)
    if run is None:
        raise ApiError(
            "The bulk optimization batch is missing or expired. Start it again.",
            404,
            "bulk_optimization_not_found",
        )
    recommendations = run["recommendations"]
    if should_save and not recommendations:
        raise ApiError("There are no successful recommendations to save.")
    runs.pop(batch_id)
    if not should_save:
        return _success(
            {
                "saved": False,
                "saved_count": 0,
                "discarded_count": len(recommendations),
                "failures": [],
                "inventory_modified": False,
            }
        )

    saved: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    for (product, store), recommendation in recommendations.items():
        try:
            record = database.get_inventory_record(product, store, db_path)
            parameters = database.get_inventory_parameters(product, store, db_path)
            if not _recommendation_matches_current_inventory(
                recommendation, record, parameters
            ):
                failures.append(
                    {
                        "product_id": product,
                        "store_id": store,
                        "error": "Inventory settings changed during optimization; run it again.",
                    }
                )
                continue
            recommendation_id = database.save_recommendation(recommendation, db_path)
            saved.append(
                {
                    "product_id": product,
                    "store_id": store,
                    "recommendation_id": recommendation_id,
                    "stock_status": recommendation["stock_status"],
                }
            )
        except (ValueError, sqlite3.Error) as error:
            logger.warning(
                "Unable to save bulk recommendation for %s/%s: %s",
                product,
                store,
                error,
            )
            failures.append(
                {"product_id": product, "store_id": store, "error": str(error)}
            )
    if saved:
        _invalidate_cache()
    return _success(
        {
            "saved": True,
            "saved_count": len(saved),
            "saved_recommendations": saved,
            "failures": failures,
            "inventory_modified": False,
        }
    )


@api_blueprint.post("/inventory/optimize")
def optimize():
    body = _request_body()
    product = _required_string(body, "product_id")
    store = _required_string(body, "store_id")
    should_save = body.get("save_recommendation", False)
    if not isinstance(should_save, bool):
        raise ApiError("save_recommendation must be a boolean.")
    batch_id = body.get("batch_id")
    if batch_id is not None:
        if not isinstance(batch_id, str) or not batch_id.strip():
            raise ApiError("batch_id must be a non-empty string.")
        if should_save:
            raise ApiError(
                "Bulk calculations cannot be saved individually; confirm the batch instead."
            )
        _pending_bulk_optimization(batch_id)
    promotions = body.get("future_promotions")
    if promotions is not None and not isinstance(promotions, dict):
        raise ApiError("future_promotions must be a JSON object keyed by date.")
    unknown = sorted(
        set(body).difference(
            {
                "product_id",
                "store_id",
                "save_recommendation",
                "future_promotions",
                "batch_id",
            }
        )
    )
    if unknown:
        raise ApiError("Unsupported optimization fields: " + ", ".join(unknown))
    db_path = _require_database()
    _validate_pair(product, store, db_path)
    model = _require_model()
    daily = _require_daily_data()
    record = database.get_inventory_record(product, store, db_path)
    parameters = database.get_inventory_parameters(product, store, db_path)
    if record is None or parameters is None:
        raise ApiError("Inventory parameters are missing for this product-store pair.", 404, "product_store_not_found")
    try:
        result = optimize_inventory(
            product_id=product,
            store_id=store,
            current_stock=record["on_hand_stock"],
            on_order_stock=record["on_order_stock"],
            backorders=record["backorders"],
            lead_time_days=record["lead_time_days"],
            ordering_cost=record["ordering_cost"],
            annual_holding_cost_per_unit=record["annual_holding_cost_per_unit"],
            service_level=parameters["service_level"],
            demand_history_window_days=parameters["demand_history_window_days"],
            daily_sales=daily,
            model=model,
            future_promotions=promotions,
        )
    except ValueError as error:
        raise ApiError(str(error), 400, "forecast_or_inventory_error") from error
    result["inventory_source"] = record["inventory_source"]
    result["sales_cutoff_date"] = record["sales_cutoff_date"]
    if batch_id:
        _pending_bulk_optimization(batch_id)["recommendations"][(product, store)] = result
    recommendation_id = None
    if should_save:
        recommendation_id = database.save_recommendation(result, db_path)
        _invalidate_cache()
    return _success(
        {
            "recommendation": result,
            "saved": should_save,
            "recommendation_id": recommendation_id,
        }
    )


@api_blueprint.get("/inventory/recommendations")
def recommendation_history():
    db_path = _require_database()
    limit = _integer(
        request.args.get("limit", "100"),
        "limit",
        minimum=1,
        maximum=1000,
    )
    product = request.args.get("product_id")
    store = request.args.get("store_id")
    if product and not product.strip():
        raise ApiError("product_id cannot be empty.")
    if store and not store.strip():
        raise ApiError("store_id cannot be empty.")
    return _success(
        database.get_recommendation_history(
            product_id=product.strip() if product else None,
            store_id=store.strip() if store else None,
            limit=limit,
            db_path=db_path,
        )
    )


@api_blueprint.get("/model-performance")
def model_performance():
    metrics = _require_metrics()
    model = _state()["model"]
    charts = [
        {
            "name": label,
            "filename": filename,
            "url": f"/api/model-performance/charts/{filename}",
        }
        for label, filename in (
            ("Actual vs predicted", "model_actual_vs_predicted.png"),
            ("Random Forest vs baseline", "model_baseline_comparison.png"),
            ("Feature importance", "model_feature_importance.png"),
            ("Residual distribution", "model_residual_distribution.png"),
            ("Sample 30-day forecast", "sample_30_day_forecast.png"),
        )
        if (Path(current_app.config["REPORTS_PATH"]) / "figures" / filename).is_file()
    ]
    return _success(
        {
            "metrics": metrics,
            "model_metadata": (
                model.get("metadata", {}) if isinstance(model, dict) else {}
            ),
            "evaluation_charts": charts,
            "historical_reference_date": metrics.get("split_sizes", {})
            .get("test", {})
            .get("end_date"),
        }
    )


@api_blueprint.get("/model-performance/charts/<path:filename>")
def performance_chart(filename: str):
    allowed = {
        "model_actual_vs_predicted.png",
        "model_baseline_comparison.png",
        "model_feature_importance.png",
        "model_residual_distribution.png",
        "sample_30_day_forecast.png",
    }
    if filename not in allowed:
        raise ApiError("Unknown evaluation chart.", 404, "chart_not_found")
    directory = Path(current_app.config["REPORTS_PATH"]) / "figures"
    if not (directory / filename).is_file():
        raise ApiError("Evaluation chart is unavailable.", 404, "chart_not_found")
    return send_from_directory(directory, filename, mimetype="image/png")

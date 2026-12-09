"""Persistent SQLite storage for RetailIQ products, inventory, and decisions."""

from __future__ import annotations

import json
import sqlite3
import argparse
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Generator, Mapping

import pandas as pd

from src.inventory import (
    DEFAULT_DEMAND_HISTORY_WINDOW_DAYS,
    MAX_DEMAND_HISTORY_WINDOW_DAYS,
    MAX_LEAD_TIME_DAYS,
    _finite_number,
    _identifier,
    _positive_number,
    _service_level_z,
    _whole_number,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE_PATH = PROJECT_ROOT / "database" / "retailiq.sqlite3"
DEFAULT_SALES_PATH = PROJECT_ROOT / "data" / "processed" / "retail_sales_daily.csv"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    product_id TEXT PRIMARY KEY NOT NULL,
    product_name TEXT NOT NULL,
    category TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS stores (
    store_id TEXT PRIMARY KEY NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS inventory (
    product_id TEXT NOT NULL,
    store_id TEXT NOT NULL,
    on_hand_stock INTEGER NOT NULL CHECK (on_hand_stock >= 0),
    on_order_stock INTEGER NOT NULL DEFAULT 0 CHECK (on_order_stock >= 0),
    backorders INTEGER NOT NULL DEFAULT 0 CHECK (backorders >= 0),
    lead_time_days INTEGER NOT NULL CHECK (lead_time_days BETWEEN 1 AND 365),
    ordering_cost REAL NOT NULL CHECK (ordering_cost > 0),
    annual_holding_cost_per_unit REAL NOT NULL
        CHECK (annual_holding_cost_per_unit > 0),
    inventory_source TEXT NOT NULL,
    sales_cutoff_date TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (product_id, store_id),
    FOREIGN KEY (product_id) REFERENCES products(product_id),
    FOREIGN KEY (store_id) REFERENCES stores(store_id)
);

CREATE TABLE IF NOT EXISTS inventory_parameters (
    product_id TEXT NOT NULL,
    store_id TEXT NOT NULL,
    service_level REAL NOT NULL CHECK (service_level IN (0.90, 0.95, 0.99)),
    demand_history_window_days INTEGER NOT NULL
        CHECK (demand_history_window_days BETWEEN 2 AND 3650),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (product_id, store_id),
    FOREIGN KEY (product_id, store_id)
        REFERENCES inventory(product_id, store_id)
);

CREATE TABLE IF NOT EXISTS replenishment_recommendations (
    recommendation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id TEXT NOT NULL,
    store_id TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    historical_reference_date TEXT NOT NULL,
    forecast_start_date TEXT NOT NULL,
    service_level REAL NOT NULL CHECK (service_level IN (0.90, 0.95, 0.99)),
    demand_history_window_days INTEGER NOT NULL,
    daily_demand_std_dev REAL NOT NULL CHECK (daily_demand_std_dev >= 0),
    safety_stock REAL NOT NULL CHECK (safety_stock >= 0),
    forecasted_demand_during_lead_time REAL NOT NULL
        CHECK (forecasted_demand_during_lead_time >= 0),
    reorder_point REAL NOT NULL CHECK (reorder_point >= 0),
    estimated_annual_demand REAL NOT NULL CHECK (estimated_annual_demand >= 0),
    eoq REAL NOT NULL CHECK (eoq >= 0),
    on_hand_stock INTEGER NOT NULL CHECK (on_hand_stock >= 0),
    on_order_stock INTEGER NOT NULL CHECK (on_order_stock >= 0),
    backorders INTEGER NOT NULL CHECK (backorders >= 0),
    inventory_position INTEGER NOT NULL,
    order_up_to_level REAL NOT NULL CHECK (order_up_to_level >= 0),
    days_of_stock_remaining REAL CHECK (
        days_of_stock_remaining IS NULL OR days_of_stock_remaining >= 0
    ),
    stock_status TEXT NOT NULL CHECK (
        stock_status IN ('Out of Stock', 'Reorder Required', 'Healthy Stock', 'Overstock')
    ),
    recommended_order_quantity INTEGER NOT NULL
        CHECK (recommended_order_quantity >= 0),
    recommendation_explanation TEXT NOT NULL,
    recommendation_json TEXT NOT NULL,
    FOREIGN KEY (product_id, store_id)
        REFERENCES inventory(product_id, store_id)
);

CREATE INDEX IF NOT EXISTS idx_recommendations_pair_created
    ON replenishment_recommendations(product_id, store_id, created_at);
"""


@contextmanager
def _connection(
    db_path: str | Path | None = None,
) -> Generator[sqlite3.Connection, None, None]:
    path = Path(db_path) if db_path else DEFAULT_DATABASE_PATH
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database(
    data_path: str | Path | None = None,
    db_path: str | Path | None = None,
    source_label: str | None = None,
) -> dict[str, int]:
    """Create tables and seed missing records from the latest sales snapshot."""
    sales_path = Path(data_path) if data_path else DEFAULT_SALES_PATH
    if not sales_path.is_file():
        raise FileNotFoundError(f"Processed sales data does not exist: {sales_path}")
    daily = pd.read_csv(sales_path, parse_dates=["Date"])
    required = {
        "Date",
        "Store_ID",
        "Product_ID",
        "Product_Name",
        "Category",
        "Current_Stock",
        "Lead_Time_Days",
        "Ordering_Cost",
        "Annual_Holding_Cost",
    }
    missing = sorted(required.difference(daily.columns))
    if missing:
        raise ValueError("Processed sales is missing columns: " + ", ".join(missing))
    daily["Date"] = pd.to_datetime(daily["Date"], errors="coerce")
    if daily.empty or daily["Date"].isna().any():
        raise ValueError("Processed sales must contain valid dated inventory rows")

    provenance = source_label or _inventory_source_label(sales_path)
    latest = (
        daily.sort_values("Date")
        .groupby(["Product_ID", "Store_ID"], sort=True, as_index=False)
        .tail(1)
    )
    product_records = (
        daily.sort_values("Date")
        .groupby("Product_ID", sort=True, as_index=False)
        .tail(1)
    )
    store_ids = sorted(daily["Store_ID"].astype(str).unique())

    with _connection(db_path) as connection:
        connection.executescript(_SCHEMA)
        connection.executemany(
            """
            INSERT OR IGNORE INTO products (product_id, product_name, category)
            VALUES (?, ?, ?)
            """,
            [
                (str(row.Product_ID), str(row.Product_Name), str(row.Category))
                for row in product_records.itertuples(index=False)
            ],
        )
        connection.executemany(
            "INSERT OR IGNORE INTO stores (store_id) VALUES (?)",
            [(store_id,) for store_id in store_ids],
        )
        inventory_rows = []
        parameter_rows = []
        cutoff_date = daily["Date"].max().strftime("%Y-%m-%d")
        for row in latest.itertuples(index=False):
            product_id = str(row.Product_ID)
            store_id = str(row.Store_ID)
            inventory_rows.append(
                (
                    product_id,
                    store_id,
                    _whole_number(row.Current_Stock, "current_stock", minimum=0),
                    _whole_number(
                        row.Lead_Time_Days,
                        "lead_time_days",
                        minimum=1,
                        maximum=MAX_LEAD_TIME_DAYS,
                    ),
                    _positive_number(row.Ordering_Cost, "ordering_cost"),
                    _positive_number(
                        row.Annual_Holding_Cost, "annual_holding_cost_per_unit"
                    ),
                    provenance,
                    cutoff_date,
                )
            )
            parameter_rows.append(
                (
                    product_id,
                    store_id,
                    0.95,
                    DEFAULT_DEMAND_HISTORY_WINDOW_DAYS,
                )
            )
        connection.executemany(
            """
            INSERT OR IGNORE INTO inventory (
                product_id, store_id, on_hand_stock, lead_time_days,
                ordering_cost, annual_holding_cost_per_unit, inventory_source,
                sales_cutoff_date
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            inventory_rows,
        )
        connection.executemany(
            """
            INSERT OR IGNORE INTO inventory_parameters (
                product_id, store_id, service_level, demand_history_window_days
            ) VALUES (?, ?, ?, ?)
            """,
            parameter_rows,
        )
        counts = {
            table: int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in (
                "products",
                "stores",
                "inventory",
                "inventory_parameters",
                "replenishment_recommendations",
            )
        }
    return counts


def get_products(db_path: str | Path | None = None) -> list[dict[str, Any]]:
    with _connection(db_path) as connection:
        rows = connection.execute(
            "SELECT product_id, product_name, category, created_at "
            "FROM products ORDER BY product_id"
        ).fetchall()
    return [dict(row) for row in rows]


def get_stores(db_path: str | Path | None = None) -> list[dict[str, Any]]:
    with _connection(db_path) as connection:
        rows = connection.execute(
            "SELECT store_id, created_at FROM stores ORDER BY store_id"
        ).fetchall()
    return [dict(row) for row in rows]


def get_inventory(
    product_id: str | None = None,
    store_id: str | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    clauses = []
    values: list[str] = []
    if product_id is not None:
        clauses.append("i.product_id = ?")
        values.append(_identifier(product_id, "product_id"))
    if store_id is not None:
        clauses.append("i.store_id = ?")
        values.append(_identifier(store_id, "store_id"))
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with _connection(db_path) as connection:
        rows = connection.execute(
            f"""
            SELECT i.*, p.product_name, p.category, ip.service_level,
                   ip.demand_history_window_days
            FROM inventory AS i
            JOIN products AS p ON p.product_id = i.product_id
            JOIN inventory_parameters AS ip
              ON ip.product_id = i.product_id AND ip.store_id = i.store_id
            {where}
            ORDER BY i.store_id, i.product_id
            """,
            values,
        ).fetchall()
    return [dict(row) for row in rows]


def get_inventory_record(
    product_id: str,
    store_id: str,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    rows = get_inventory(product_id=product_id, store_id=store_id, db_path=db_path)
    return rows[0] if rows else None


def get_inventory_parameters(
    product_id: str,
    store_id: str,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    product = _identifier(product_id, "product_id")
    store = _identifier(store_id, "store_id")
    with _connection(db_path) as connection:
        row = connection.execute(
            """
            SELECT product_id, store_id, service_level,
                   demand_history_window_days, created_at, updated_at
            FROM inventory_parameters
            WHERE product_id = ? AND store_id = ?
            """,
            (product, store),
        ).fetchone()
    return dict(row) if row else None


def update_stock_quantities(
    product_id: str,
    store_id: str,
    *,
    on_hand_stock: int | None = None,
    on_order_stock: int | None = None,
    backorders: int | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    return update_inventory(
        product_id,
        store_id,
        on_hand_stock=on_hand_stock,
        on_order_stock=on_order_stock,
        backorders=backorders,
        db_path=db_path,
    )


def update_inventory(
    product_id: str,
    store_id: str,
    *,
    on_hand_stock: int | None = None,
    on_order_stock: int | None = None,
    backorders: int | None = None,
    lead_time_days: int | None = None,
    ordering_cost: float | None = None,
    annual_holding_cost_per_unit: float | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    result = update_inventory_settings(
        product_id,
        store_id,
        on_hand_stock=on_hand_stock,
        on_order_stock=on_order_stock,
        backorders=backorders,
        lead_time_days=lead_time_days,
        ordering_cost=ordering_cost,
        annual_holding_cost_per_unit=annual_holding_cost_per_unit,
        db_path=db_path,
    )
    return result["inventory"]


def update_inventory_settings(
    product_id: str,
    store_id: str,
    *,
    on_hand_stock: int | None = None,
    on_order_stock: int | None = None,
    backorders: int | None = None,
    lead_time_days: int | None = None,
    ordering_cost: float | None = None,
    annual_holding_cost_per_unit: float | None = None,
    service_level: float | None = None,
    demand_history_window_days: int | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Validate and persist inventory and parameter edits as one transaction."""
    product = _identifier(product_id, "product_id")
    store = _identifier(store_id, "store_id")
    inventory_values: dict[str, Any] = {}
    quantity_fields = {
        "on_hand_stock": on_hand_stock,
        "on_order_stock": on_order_stock,
        "backorders": backorders,
    }
    for column, value in quantity_fields.items():
        if value is not None:
            inventory_values[column] = _whole_number(value, column, minimum=0)
    if lead_time_days is not None:
        inventory_values["lead_time_days"] = _whole_number(
            lead_time_days,
            "lead_time_days",
            minimum=1,
            maximum=MAX_LEAD_TIME_DAYS,
        )
    if ordering_cost is not None:
        inventory_values["ordering_cost"] = _positive_number(ordering_cost, "ordering_cost")
    if annual_holding_cost_per_unit is not None:
        inventory_values["annual_holding_cost_per_unit"] = _positive_number(
            annual_holding_cost_per_unit, "annual_holding_cost_per_unit"
        )
    parameter_values: dict[str, Any] = {}
    if service_level is not None:
        _service_level_z(service_level)
        parameter_values["service_level"] = float(service_level)
    if demand_history_window_days is not None:
        parameter_values["demand_history_window_days"] = _whole_number(
            demand_history_window_days,
            "demand_history_window_days",
            minimum=2,
            maximum=MAX_DEMAND_HISTORY_WINDOW_DAYS,
        )
    if not inventory_values and not parameter_values:
        raise ValueError("At least one inventory field or parameter must be provided")

    with _connection(db_path) as connection:
        if inventory_values:
            assignments = ", ".join(
                f"{column} = ?" for column in inventory_values
            )
            cursor = connection.execute(
                f"""
                UPDATE inventory SET {assignments}, updated_at = CURRENT_TIMESTAMP
                WHERE product_id = ? AND store_id = ?
                """,
                list(inventory_values.values()) + [product, store],
            )
            if cursor.rowcount != 1:
                raise KeyError(f"Inventory record not found for {product}/{store}")
        if parameter_values:
            assignments = ", ".join(
                f"{column} = ?" for column in parameter_values
            )
            cursor = connection.execute(
                f"""
                UPDATE inventory_parameters
                SET {assignments}, updated_at = CURRENT_TIMESTAMP
                WHERE product_id = ? AND store_id = ?
                """,
                list(parameter_values.values()) + [product, store],
            )
            if cursor.rowcount != 1:
                raise KeyError(
                    f"Inventory parameters not found for {product}/{store}"
                )

    updated_inventory = get_inventory_record(product, store, db_path)
    updated_parameters = get_inventory_parameters(product, store, db_path)
    if updated_inventory is None and inventory_values:
        raise RuntimeError(f"Inventory update did not persist for {product}/{store}")
    if updated_parameters is None and parameter_values:
        raise RuntimeError(f"Parameter update did not persist for {product}/{store}")
    return {
        "inventory": updated_inventory,
        "parameters": updated_parameters,
    }


def update_inventory_parameters(
    product_id: str,
    store_id: str,
    *,
    service_level: float | None = None,
    demand_history_window_days: int | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    result = update_inventory_settings(
        product_id,
        store_id,
        service_level=service_level,
        demand_history_window_days=demand_history_window_days,
        db_path=db_path,
    )
    return result["parameters"]


def save_recommendation(
    recommendation: Mapping[str, Any],
    db_path: str | Path | None = None,
) -> int:
    required = {
        "product_id",
        "store_id",
        "historical_reference_date",
        "forecast_start_date",
        "service_level",
        "demand_history_window_days",
        "historical_daily_demand_std_dev",
        "safety_stock",
        "forecasted_demand_during_lead_time",
        "reorder_point",
        "estimated_annual_demand",
        "eoq",
        "current_stock",
        "on_order_stock",
        "backorders",
        "inventory_position",
        "order_up_to_level",
        "days_of_stock_remaining",
        "stock_status",
        "recommended_order_quantity",
        "recommendation_explanation",
    }
    missing = sorted(required.difference(recommendation))
    if missing:
        raise ValueError("Recommendation is missing fields: " + ", ".join(missing))
    product = _identifier(recommendation["product_id"], "product_id")
    store = _identifier(recommendation["store_id"], "store_id")
    service_level = _finite_number(recommendation["service_level"], "service_level")
    _service_level_z(service_level)
    window = _whole_number(
        recommendation["demand_history_window_days"],
        "demand_history_window_days",
        minimum=2,
        maximum=MAX_DEMAND_HISTORY_WINDOW_DAYS,
    )
    days_of_stock = recommendation["days_of_stock_remaining"]
    if days_of_stock is not None:
        days_of_stock = _finite_number(days_of_stock, "days_of_stock_remaining")
        if days_of_stock < 0:
            raise ValueError("days_of_stock_remaining cannot be negative")
    stock_status = recommendation["stock_status"]
    if stock_status not in {
        "Out of Stock",
        "Reorder Required",
        "Healthy Stock",
        "Overstock",
    }:
        raise ValueError("Unsupported stock_status")

    serialized = json.dumps(dict(recommendation), allow_nan=False)
    fields = (
        "product_id",
        "store_id",
        "historical_reference_date",
        "forecast_start_date",
        "service_level",
        "demand_history_window_days",
        "daily_demand_std_dev",
        "safety_stock",
        "forecasted_demand_during_lead_time",
        "reorder_point",
        "estimated_annual_demand",
        "eoq",
        "on_hand_stock",
        "on_order_stock",
        "backorders",
        "inventory_position",
        "order_up_to_level",
        "days_of_stock_remaining",
        "stock_status",
        "recommended_order_quantity",
        "recommendation_explanation",
    )
    values = [
        product,
        store,
        recommendation["historical_reference_date"],
        recommendation["forecast_start_date"],
        service_level,
        window,
        _finite_number(
            recommendation["historical_daily_demand_std_dev"],
            "historical_daily_demand_std_dev",
        ),
        _finite_number(recommendation["safety_stock"], "safety_stock"),
        _finite_number(
            recommendation["forecasted_demand_during_lead_time"],
            "forecasted_demand_during_lead_time",
        ),
        _finite_number(recommendation["reorder_point"], "reorder_point"),
        _finite_number(
            recommendation["estimated_annual_demand"], "estimated_annual_demand"
        ),
        _finite_number(recommendation["eoq"], "eoq"),
        _whole_number(recommendation["current_stock"], "current_stock", minimum=0),
        _whole_number(recommendation["on_order_stock"], "on_order_stock", minimum=0),
        _whole_number(recommendation["backorders"], "backorders", minimum=0),
        int(recommendation["inventory_position"]),
        _finite_number(recommendation["order_up_to_level"], "order_up_to_level"),
        days_of_stock,
        stock_status,
        _whole_number(
            recommendation["recommended_order_quantity"],
            "recommended_order_quantity",
            minimum=0,
        ),
        str(recommendation["recommendation_explanation"]),
        serialized,
    ]
    columns = ", ".join(fields) + ", recommendation_json"
    placeholders = ", ".join("?" for _ in values)
    with _connection(db_path) as connection:
        cursor = connection.execute(
            f"INSERT INTO replenishment_recommendations ({columns}) "
            f"VALUES ({placeholders})",
            values,
        )
        return int(cursor.lastrowid)


def get_recommendation_history(
    product_id: str | None = None,
    store_id: str | None = None,
    limit: int = 100,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    limit_value = _whole_number(limit, "limit", minimum=1, maximum=10000)
    clauses = []
    values: list[Any] = []
    if product_id is not None:
        clauses.append("product_id = ?")
        values.append(_identifier(product_id, "product_id"))
    if store_id is not None:
        clauses.append("store_id = ?")
        values.append(_identifier(store_id, "store_id"))
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    values.append(limit_value)
    with _connection(db_path) as connection:
        rows = connection.execute(
            f"""
            SELECT * FROM replenishment_recommendations
            {where}
            ORDER BY recommendation_id DESC
            LIMIT ?
            """,
            values,
        ).fetchall()
    records = []
    for row in rows:
        record = dict(row)
        record["recommendation"] = json.loads(record.pop("recommendation_json"))
        records.append(record)
    return records


def foreign_keys_enabled(db_path: str | Path | None = None) -> bool:
    with _connection(db_path) as connection:
        return bool(connection.execute("PRAGMA foreign_keys").fetchone()[0])


def _inventory_source_label(sales_path: Path) -> str:
    project_root = sales_path.resolve().parents[2]
    report_path = project_root / "reports" / "data_quality_summary.json"
    source = "Processed historical sales snapshot"
    if report_path.is_file():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        source = str(report.get("source", source))
    if source.lower().startswith("synthetic"):
        return "Synthetic demonstration inventory from processed sales snapshot"
    return f"Historical sales snapshot: {source}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, help="Processed daily sales CSV.")
    parser.add_argument("--database", type=Path, help="SQLite database output path.")
    args = parser.parse_args()
    counts = initialize_database(data_path=args.data, db_path=args.database)
    print(f"SQLite database initialized: {args.database or DEFAULT_DATABASE_PATH}")
    for table, count in counts.items():
        print(f"{table}: {count}")


if __name__ == "__main__":
    main()

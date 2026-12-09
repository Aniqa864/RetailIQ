"""Flask application factory for the RetailIQ API and dashboard."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
from flask import Flask, request

from src import database
from src.api import api_blueprint
from src.model_training import load_model
from src.views import web_blueprint

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def create_app(config: dict[str, Any] | None = None) -> Flask:
    """Create the web app without training, seeding, or modifying project data."""
    app = Flask(
        "retailiq",
        template_folder=str(PROJECT_ROOT / "templates"),
        static_folder=str(PROJECT_ROOT / "static"),
        static_url_path="/static",
    )
    app.config.from_mapping(
        DATABASE_PATH=database.DEFAULT_DATABASE_PATH,
        SALES_DATA_PATH=database.DEFAULT_SALES_PATH,
        MODEL_PATH=PROJECT_ROOT / "models" / "retail_rf_pipeline.joblib",
        METRICS_PATH=PROJECT_ROOT / "reports" / "model_metrics.json",
        REPORTS_PATH=PROJECT_ROOT / "reports",
        CACHE_TTL_SECONDS=90,
    )
    if config:
        app.config.update(config)

    state: dict[str, Any] = {
        "database_path": Path(app.config["DATABASE_PATH"]),
        "daily_data": None,
        "daily_data_error": None,
        "model": None,
        "model_error": None,
        "metrics": None,
        "metrics_error": None,
        "cache": {},
    }

    sales_path = Path(app.config["SALES_DATA_PATH"])
    try:
        if not sales_path.is_file():
            raise FileNotFoundError(f"Historical sales data does not exist: {sales_path}")
        daily = pd.read_csv(sales_path, parse_dates=["Date"])
        required_columns = {
            "Date",
            "Store_ID",
            "Product_ID",
            "Product_Name",
            "Category",
            "Units_Sold",
            "Unit_Price",
            "Promotion",
        }
        missing = sorted(required_columns.difference(daily.columns))
        if missing:
            raise ValueError(
                "Historical sales data is missing columns: " + ", ".join(missing)
            )
        daily["Date"] = pd.to_datetime(daily["Date"], errors="coerce")
        if daily.empty or daily["Date"].isna().any():
            raise ValueError("Historical sales data must contain valid dated rows")
        daily["Store_ID"] = daily["Store_ID"].astype(str).str.strip()
        daily["Product_ID"] = daily["Product_ID"].astype(str).str.strip()
        daily["Units_Sold"] = pd.to_numeric(daily["Units_Sold"], errors="coerce")
        daily["Unit_Price"] = pd.to_numeric(daily["Unit_Price"], errors="coerce")
        if (
            daily["Units_Sold"].isna().any()
            or daily["Unit_Price"].isna().any()
            or (daily["Units_Sold"] < 0).any()
            or (daily["Unit_Price"] < 0).any()
        ):
            raise ValueError("Historical sales contains invalid demand or prices")
        state["daily_data"] = daily.sort_values(
            ["Date", "Store_ID", "Product_ID"], ignore_index=True
        )
    except Exception as error:
        app.logger.exception("Unable to load historical sales data")
        state["daily_data_error"] = str(error)

    model_path = Path(app.config["MODEL_PATH"])
    try:
        state["model"] = load_model(model_path)
    except Exception as error:
        app.logger.exception("Unable to load the saved forecasting model")
        state["model_error"] = str(error)

    metrics_path = Path(app.config["METRICS_PATH"])
    try:
        if not metrics_path.is_file():
            raise FileNotFoundError(f"Model metrics do not exist: {metrics_path}")
        state["metrics"] = json.loads(metrics_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        app.logger.exception("Unable to load the saved model metrics")
        state["metrics_error"] = str(error)

    app.extensions["retailiq"] = state
    app.register_blueprint(api_blueprint)
    app.register_blueprint(web_blueprint)

    @app.errorhandler(404)
    def handle_not_found(_error: Exception) -> tuple[Any, int] | Any:
        _ = _error
        if request.path.startswith("/api/"):
            return {
                "success": False,
                "error": {
                    "code": "not_found",
                    "message": "The requested API resource does not exist.",
                },
            }, 404
        return "Page not found", 404

    return app

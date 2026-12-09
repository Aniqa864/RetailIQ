"""Dashboard page routes."""

from __future__ import annotations

from flask import Blueprint, render_template

web_blueprint = Blueprint("web", __name__)


@web_blueprint.get("/")
def overview() -> str:
    return render_template("overview.html", page_title="Overview", active_page="overview")


@web_blueprint.get("/analytics")
def analytics() -> str:
    return render_template(
        "sales_analytics.html",
        page_title="Sales Analytics",
        active_page="analytics",
    )


@web_blueprint.get("/forecast")
def forecast() -> str:
    return render_template(
        "forecast.html",
        page_title="Demand Forecasting",
        active_page="forecast",
    )


@web_blueprint.get("/inventory")
def inventory() -> str:
    return render_template(
        "inventory.html",
        page_title="Inventory Management",
        active_page="inventory",
    )


@web_blueprint.get("/model-performance")
def model_performance() -> str:
    return render_template(
        "model_performance.html",
        page_title="Model Performance",
        active_page="model-performance",
    )


@web_blueprint.get("/about")
def about() -> str:
    return render_template("about.html", page_title="About RetailIQ", active_page="about")

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from src.database import (
    DEFAULT_SALES_PATH,
    get_inventory_record,
    get_recommendation_history,
    initialize_database,
)
from src.webapp import create_app


@pytest.fixture(scope="module")
def app(tmp_path_factory: pytest.TempPathFactory):
    database_path = tmp_path_factory.mktemp("retailiq-api") / "retailiq-test.sqlite3"
    initialize_database(data_path=DEFAULT_SALES_PATH, db_path=database_path)
    application = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": database_path,
            "CACHE_TTL_SECONDS": 0,
        }
    )
    application.config["TEST_DATABASE_PATH"] = database_path
    return application


@pytest.fixture
def client(app):
    return app.test_client()


def _data(response) -> dict[str, Any]:
    assert response.is_json
    payload = response.get_json()
    assert payload["success"] is True
    return payload["data"]


def _fake_inventory_recommendation(**values: Any) -> dict[str, Any]:
    inventory_position = (
        values["current_stock"] + values["on_order_stock"] - values["backorders"]
    )
    return {
        "product_id": values["product_id"],
        "store_id": values["store_id"],
        "historical_reference_date": "2025-12-31",
        "forecast_start_date": "2026-01-01",
        "service_level": values["service_level"],
        "demand_history_window_days": values["demand_history_window_days"],
        "lead_time_days": values["lead_time_days"],
        "ordering_cost": values["ordering_cost"],
        "annual_holding_cost_per_unit": values["annual_holding_cost_per_unit"],
        "historical_daily_demand_std_dev": 2.0,
        "safety_stock": 4.0,
        "forecasted_demand_during_lead_time": 10.0,
        "reorder_point": 14.0,
        "estimated_annual_demand": 1000.0,
        "eoq": 100.0,
        "current_stock": values["current_stock"],
        "on_order_stock": values["on_order_stock"],
        "backorders": values["backorders"],
        "inventory_position": inventory_position,
        "order_up_to_level": 114.0,
        "days_of_stock_remaining": 10.0,
        "stock_status": "Healthy Stock",
        "recommended_order_quantity": 0,
        "recommendation_explanation": "No replenishment is currently required.",
    }


@pytest.mark.parametrize(
    "path, heading",
    [
        ("/", "Overview"),
        ("/analytics", "Sales Analytics"),
        ("/forecast", "Demand Forecasting"),
        ("/inventory", "Inventory Management"),
        ("/model-performance", "Model Performance"),
        ("/about", "About RetailIQ"),
    ],
)
def test_dashboard_pages_render(client, path: str, heading: str) -> None:
    response = client.get(path)
    assert response.status_code == 200
    assert heading.encode() in response.data
    assert b"Synthetic demonstration data" in response.data


def test_health_products_and_stores_use_existing_seeded_database(client) -> None:
    health = _data(client.get("/api/health"))
    assert health["status"] == "healthy"
    assert health["components"]["historical_sales"]["cutoff_date"] == "2025-12-31"
    assert len(_data(client.get("/api/products"))) == 10
    assert len(_data(client.get("/api/stores"))) == 5


def test_overview_and_filtered_analytics_are_based_on_historical_rows(client) -> None:
    overview = _data(client.get("/api/overview"))
    assert overview["source_label"] == "Synthetic demonstration data"
    assert overview["historical_reference_date"] == "2025-12-31"
    assert overview["kpis"]["total_units_sold"] == pytest.approx(534312)
    assert overview["inventory"]["total_pairs"] == 50

    analytics = _data(
        client.get("/api/analytics?product_id=P001&store_id=S001&start_date=2025-12-01")
    )
    assert analytics["summary"]["rows"] == 31
    assert analytics["summary"]["total_units_sold"] > 0
    assert all(row["Date"] >= "2025-12-01" for row in analytics["daily_sales"])
    chart_data = _data(client.get("/api/analytics"))
    assert {row["Store_ID"] for row in chart_data["revenue_by_store"]} == {
        "S001",
        "S002",
        "S003",
        "S004",
        "S005",
    }
    assert {row["Promotion"] for row in chart_data["promotion_comparison"]} == {
        False,
        True,
    }
    export = client.get("/api/analytics/export?product_id=P001&store_id=S001")
    assert export.status_code == 200
    assert export.mimetype == "text/csv"
    assert b"Product_ID" in export.data


def test_sales_history_and_recursive_forecast_use_valid_pair_and_horizon(client) -> None:
    history = _data(
        client.get("/api/sales-history?product_id=P001&store_id=S001")
    )
    assert history["historical_reference_date"] == "2025-12-31"
    assert len(history["rows"]) == 731

    forecast = _data(
        client.post(
            "/api/forecast",
            json={"product_id": "P001", "store_id": "S001", "horizon": 7},
        )
    )
    assert forecast["horizon_days"] == 7
    assert len(forecast["forecast"]) == 7
    assert forecast["forecast_start_date"] == "2026-01-01"
    assert all(row["Forecast_Units"] >= 0 for row in forecast["forecast"])
    assert forecast["assumptions"]["synthetic_demo_data"] is True


def test_invalid_api_inputs_return_consistent_json_errors(client, app) -> None:
    invalid_forecast = client.post(
        "/api/forecast",
        json={"product_id": "P001", "store_id": "S001", "horizon": 8},
    )
    assert invalid_forecast.status_code == 400
    assert invalid_forecast.get_json()["success"] is False
    assert invalid_forecast.get_json()["error"]["code"] == "invalid_request"

    invalid_pair = client.post(
        "/api/forecast",
        json={"product_id": "missing", "store_id": "S001", "horizon": 7},
    )
    assert invalid_pair.status_code == 404
    assert invalid_pair.get_json()["error"]["code"] == "product_store_not_found"

    invalid_update = client.post(
        "/api/inventory/update",
        json={"product_id": "P009", "store_id": "S005", "on_hand_stock": -1},
    )
    assert invalid_update.status_code == 400
    assert invalid_update.get_json()["success"] is False

    database_path = app.config["TEST_DATABASE_PATH"]
    before_invalid_update = get_inventory_record("P009", "S005", database_path)
    invalid_combined_update = client.post(
        "/api/inventory/update",
        json={
            "product_id": "P009",
            "store_id": "S005",
            "on_hand_stock": before_invalid_update["on_hand_stock"] + 100,
            "service_level": 0.92,
        },
    )
    assert invalid_combined_update.status_code == 400
    after_invalid_update = get_inventory_record("P009", "S005", database_path)
    assert after_invalid_update["on_hand_stock"] == before_invalid_update["on_hand_stock"]
    assert after_invalid_update["service_level"] == before_invalid_update["service_level"]

    unknown_route = client.get("/api/no-such-endpoint")
    assert unknown_route.status_code == 404
    assert unknown_route.get_json()["error"]["code"] == "not_found"

    malformed_json = client.post(
        "/api/forecast",
        data="{",
        content_type="application/json",
    )
    assert malformed_json.status_code == 400
    assert malformed_json.get_json()["error"]["code"] == "invalid_request"

    missing_parameters = client.get("/api/sales-history")
    assert missing_parameters.status_code == 400
    assert missing_parameters.get_json()["success"] is False

    reversed_dates = client.get(
        "/api/analytics?start_date=2025-03-10&end_date=2025-03-01"
    )
    assert reversed_dates.status_code == 400
    assert reversed_dates.get_json()["success"] is False

    injection_like_filter = client.get(
        "/api/inventory?product_id=P001%27%20OR%201%3D1%20--"
    )
    assert injection_like_filter.status_code == 404
    assert injection_like_filter.get_json()["error"]["code"] == "product_not_found"

    recommendation_history = client.get("/api/inventory/recommendations?limit=1")
    assert recommendation_history.status_code == 200
    assert recommendation_history.get_json()["success"] is True


def test_inventory_filters_update_and_persistence_across_app_instances(app, client) -> None:
    database_path: Path = app.config["TEST_DATABASE_PATH"]
    before = get_inventory_record("P009", "S005", database_path)
    assert before is not None
    response = client.post(
        "/api/inventory/update",
        json={
            "product_id": "P009",
            "store_id": "S005",
            "on_hand_stock": before["on_hand_stock"] + 7,
            "on_order_stock": 4,
            "service_level": 0.99,
        },
    )
    assert response.status_code == 200
    saved = response.get_json()["data"]
    assert saved["inventory"]["on_hand_stock"] == before["on_hand_stock"] + 7
    assert saved["inventory"]["on_order_stock"] == 4
    assert saved["parameters"]["service_level"] == 0.99

    filtered = _data(client.get("/api/inventory?product_id=P009&store_id=S005"))
    assert len(filtered["inventory"]) == 1
    assert filtered["inventory"][0]["on_hand_stock"] == before["on_hand_stock"] + 7

    restarted_client = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": database_path,
            "CACHE_TTL_SECONDS": 0,
        }
    ).test_client()
    restarted = _data(restarted_client.get("/api/inventory?product_id=P009&store_id=S005"))
    assert restarted["inventory"][0]["on_hand_stock"] == before["on_hand_stock"] + 7


def test_real_model_inventory_recommendation_is_saved_only_when_requested(client, app) -> None:
    database_path: Path = app.config["TEST_DATABASE_PATH"]
    stock_before = get_inventory_record("P001", "S001", database_path)["on_hand_stock"]
    previous = get_recommendation_history(
        product_id="P001", store_id="S001", db_path=database_path
    )
    result = client.post(
        "/api/inventory/optimize",
        json={"product_id": "P001", "store_id": "S001"},
    )
    assert result.status_code == 200
    payload = result.get_json()["data"]
    assert payload["saved"] is False
    assert payload["recommendation"]["historical_reference_date"] == "2025-12-31"
    assert payload["recommendation"]["lead_time_days"] >= 1
    assert get_recommendation_history(
        product_id="P001", store_id="S001", db_path=database_path
    ) == previous
    assert get_inventory_record("P001", "S001", database_path)["on_hand_stock"] == stock_before

    saved_result = client.post(
        "/api/inventory/optimize",
        json={
            "product_id": "P001",
            "store_id": "S001",
            "save_recommendation": True,
        },
    )
    assert saved_result.status_code == 200
    saved_payload = saved_result.get_json()["data"]
    assert saved_payload["saved"] is True
    assert saved_payload["recommendation_id"] is not None
    assert len(
        get_recommendation_history(
            product_id="P001", store_id="S001", db_path=database_path
        )
    ) == len(previous) + 1
    assert get_inventory_record("P001", "S001", database_path)["on_hand_stock"] == stock_before


def test_bulk_optimization_handles_pair_failures_and_saves_without_changing_stock(
    client, app, monkeypatch
) -> None:
    import src.api as api

    database_path: Path = app.config["TEST_DATABASE_PATH"]
    inventory = _data(client.get("/api/inventory"))["inventory"]
    assert len(inventory) == 50
    before_history = get_recommendation_history(db_path=database_path, limit=1000)
    original_stock = {
        (row["product_id"], row["store_id"]): row["on_hand_stock"] for row in inventory
    }
    calls = []

    def fake_optimizer(**values: Any) -> dict[str, Any]:
        calls.append((values["product_id"], values["store_id"]))
        if (values["product_id"], values["store_id"]) == ("P001", "S001"):
            raise ValueError("simulated pair failure")
        return _fake_inventory_recommendation(**values)

    monkeypatch.setattr(api, "optimize_inventory", fake_optimizer)
    batch = _data(client.post("/api/inventory/optimization-batches", json={}))
    successful = 0
    failed = 0
    for row in inventory:
        response = client.post(
            "/api/inventory/optimize",
            json={
                "product_id": row["product_id"],
                "store_id": row["store_id"],
                "batch_id": batch["batch_id"],
            },
        )
        if (row["product_id"], row["store_id"]) == ("P001", "S001"):
            assert response.status_code == 400
            failed += 1
        else:
            assert response.status_code == 200
            successful += 1

    assert len(calls) == 50
    assert successful == 49
    assert failed == 1
    assert get_recommendation_history(db_path=database_path, limit=1000) == before_history

    saved = _data(
        client.post(
            "/api/inventory/optimization-batches/complete",
            json={"batch_id": batch["batch_id"], "save_recommendations": True},
        )
    )
    assert saved["saved"] is True
    assert saved["saved_count"] == 49
    assert saved["failures"] == []
    assert saved["inventory_modified"] is False
    assert len(get_recommendation_history(db_path=database_path, limit=1000)) == (
        len(before_history) + 49
    )
    for pair, stock in original_stock.items():
        assert get_inventory_record(*pair, db_path=database_path)["on_hand_stock"] == stock


def test_bulk_optimization_can_be_discarded_without_saving(client, app, monkeypatch) -> None:
    import src.api as api

    database_path: Path = app.config["TEST_DATABASE_PATH"]
    before = get_recommendation_history(
        product_id="P002", store_id="S001", db_path=database_path
    )
    stock_before = get_inventory_record("P002", "S001", database_path)["on_hand_stock"]
    monkeypatch.setattr(api, "optimize_inventory", _fake_inventory_recommendation)
    batch = _data(client.post("/api/inventory/optimization-batches", json={}))
    optimized = client.post(
        "/api/inventory/optimize",
        json={"product_id": "P002", "store_id": "S001", "batch_id": batch["batch_id"]},
    )
    assert optimized.status_code == 200
    discarded = _data(
        client.post(
            "/api/inventory/optimization-batches/complete",
            json={"batch_id": batch["batch_id"], "save_recommendations": False},
        )
    )
    assert discarded == {
        "saved": False,
        "saved_count": 0,
        "discarded_count": 1,
        "failures": [],
        "inventory_modified": False,
    }
    assert get_recommendation_history(
        product_id="P002", store_id="S001", db_path=database_path
    ) == before
    assert get_inventory_record("P002", "S001", database_path)["on_hand_stock"] == stock_before


def test_model_performance_endpoint_returns_measured_metrics_and_chart(client) -> None:
    performance = _data(client.get("/api/model-performance"))
    assert performance["metrics"]["test"]["random_forest"]["MAE"] == pytest.approx(
        3.5643965002
    )
    assert performance["historical_reference_date"] == "2025-12-31"
    assert {chart["filename"] for chart in performance["evaluation_charts"]} == {
        "model_actual_vs_predicted.png",
        "model_baseline_comparison.png",
        "model_feature_importance.png",
        "model_residual_distribution.png",
        "sample_30_day_forecast.png",
    }
    assert client.get(performance["evaluation_charts"][0]["url"]).mimetype == "image/png"


def test_unavailable_artifacts_return_generic_errors_without_local_paths(tmp_path) -> None:
    database_path = tmp_path / "private" / "inventory.sqlite3"
    initialize_database(data_path=DEFAULT_SALES_PATH, db_path=database_path)
    private_data_path = tmp_path / "private" / "missing-sales.csv"
    private_model_path = tmp_path / "private" / "missing-model.joblib"
    private_metrics_path = tmp_path / "private" / "missing-metrics.json"
    app = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": database_path,
            "SALES_DATA_PATH": private_data_path,
            "MODEL_PATH": private_model_path,
            "METRICS_PATH": private_metrics_path,
        }
    )
    client = app.test_client()

    health_response = client.get("/api/health")
    assert health_response.status_code == 200
    health = health_response.get_json()["data"]
    assert health["status"] == "degraded"
    assert all("path" not in component and "error" not in component
               for component in health["components"].values())
    assert str(tmp_path) not in health_response.get_data(as_text=True)

    unavailable_data = client.get("/api/analytics")
    assert unavailable_data.status_code == 503
    assert "missing-sales.csv" not in unavailable_data.get_data(as_text=True)
    assert "Traceback" not in unavailable_data.get_data(as_text=True)

    unavailable_model = client.post(
        "/api/forecast",
        json={"product_id": "P001", "store_id": "S001", "horizon": 7},
    )
    assert unavailable_model.status_code == 503
    assert "missing-model.joblib" not in unavailable_model.get_data(as_text=True)
    assert "Traceback" not in unavailable_model.get_data(as_text=True)

    unavailable_metrics = client.get("/api/model-performance")
    assert unavailable_metrics.status_code == 503
    assert "missing-metrics.json" not in unavailable_metrics.get_data(as_text=True)
    assert "Traceback" not in unavailable_metrics.get_data(as_text=True)


def test_missing_database_error_does_not_disclose_path(tmp_path) -> None:
    private_database_path = tmp_path / "private" / "missing.sqlite3"
    app = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": private_database_path,
        }
    )

    response = app.test_client().get("/api/products")

    assert response.status_code == 503
    assert str(tmp_path) not in response.get_data(as_text=True)
    assert "Traceback" not in response.get_data(as_text=True)


def test_model_loads_once_and_is_reused_by_forecast_requests(monkeypatch, app) -> None:
    import src.webapp as webapp

    calls = []
    original_load_model = webapp.load_model

    def tracked_load_model(path):
        calls.append(path)
        return original_load_model(path)

    monkeypatch.setattr(webapp, "load_model", tracked_load_model)
    application = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": app.config["TEST_DATABASE_PATH"],
            "CACHE_TTL_SECONDS": 0,
        }
    )
    client = application.test_client()

    for horizon in (7, 14):
        response = client.post(
            "/api/forecast",
            json={"product_id": "P001", "store_id": "S001", "horizon": horizon},
        )
        assert response.status_code == 200

    assert len(calls) == 1


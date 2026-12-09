import pandas as pd
import pytest

from src.data_pipeline import (
    REQUIRED_COLUMNS,
    generate_synthetic_data,
    preprocess_data,
    run_pipeline,
)
from src.eda import generate_eda


def _example_row(**overrides):
    row = {
        "Date": "2025-01-15",
        "Store_ID": "S001",
        "Product_ID": "P001",
        "Product_Name": "Bread",
        "Category": "Grocery",
        "Units_Sold": 2,
        "Unit_Price": 2.5,
        "Promotion": False,
        "Current_Stock": 20,
        "Lead_Time_Days": 3,
        "Ordering_Cost": 25.0,
        "Annual_Holding_Cost": 0.45,
    }
    row.update(overrides)
    return row


def test_synthetic_generation_is_reproducible_and_has_required_schema():
    first = generate_synthetic_data("2025-01-01", "2025-01-03")
    second = generate_synthetic_data("2025-01-01", "2025-01-03")

    pd.testing.assert_frame_equal(first, second)
    assert tuple(first.columns) == REQUIRED_COLUMNS
    assert len(first) == 3 * 5 * 10
    assert first["Store_ID"].nunique() == 5
    assert first["Product_ID"].nunique() == 10


def test_preprocessing_deduplicates_repairs_and_aggregates_daily_rows():
    rows = [
        _example_row(),
        _example_row(),
        _example_row(Units_Sold=3),
        _example_row(
            Store_ID="S002",
            Units_Sold=-1,
            Unit_Price=None,
            Promotion="unknown",
        ),
        _example_row(Date="not-a-date", Store_ID="S003"),
    ]
    daily, summary = preprocess_data(pd.DataFrame(rows))

    assert summary["exact_duplicates_removed"] == 1
    assert summary["invalid_dates_removed"] == 1
    assert summary["numeric_values_repaired"] == 2
    assert summary["promotion_values_defaulted"] == 1
    assert len(daily) == 2

    first_store = daily.loc[daily["Store_ID"] == "S001"].iloc[0]
    assert first_store["Units_Sold"] == 5
    assert first_store["Unit_Price"] == pytest.approx(2.5)
    repaired_store = daily.loc[daily["Store_ID"] == "S002"].iloc[0]
    assert repaired_store["Units_Sold"] == 2
    assert repaired_store["Unit_Price"] == pytest.approx(2.5)
    assert not repaired_store["Promotion"]


def test_preprocessing_rejects_missing_required_schema():
    with pytest.raises(ValueError, match="missing required columns"):
        preprocess_data(pd.DataFrame({"Date": ["2025-01-01"]}))


def test_preprocessing_rejects_input_without_valid_dates():
    with pytest.raises(ValueError, match="No rows with valid dates"):
        preprocess_data(pd.DataFrame([_example_row(Date="invalid")]))


def test_eda_writes_statistics_and_charts(tmp_path):
    daily, _ = preprocess_data(
        pd.DataFrame(
            [
                _example_row(),
                _example_row(Date="2025-01-16", Units_Sold=4, Promotion=True),
            ]
        )
    )

    result = generate_eda(daily, tmp_path / "reports", source="Test CSV")

    assert result["statistics"]["source"] == "Test CSV"
    assert result["statistics"]["total_units_sold"] == 6
    assert result["statistics"]["unique_dates"] == 2
    assert result["statistics_path"].is_file()
    assert len(result["figure_files"]) == 6


def test_pipeline_imports_csv_and_persists_phase_two_and_three_outputs(tmp_path):
    input_csv = tmp_path / "retail_input.csv"
    pd.DataFrame([_example_row()]).to_csv(input_csv, index=False)

    result = run_pipeline(input_csv=input_csv, project_root=tmp_path)

    assert result["summary"]["source"] == "Imported CSV: retail_input.csv"
    assert result["data"].shape == (1, len(REQUIRED_COLUMNS))
    assert result["processed_path"].is_file()
    assert result["summary_path"].is_file()
    assert result["eda"]["statistics_path"].is_file()
    assert len(result["eda"]["figure_files"]) == 6

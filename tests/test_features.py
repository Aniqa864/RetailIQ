import pandas as pd
import pytest

from src.features import FEATURE_COLUMNS, build_features


def _daily_data(days=40, include_second_store=False):
    rows = []
    for day in pd.date_range("2025-01-01", periods=days, freq="D"):
        offset = (day - pd.Timestamp("2025-01-01")).days
        rows.append(
            {
                "Date": day,
                "Store_ID": "S001",
                "Product_ID": "P001",
                "Units_Sold": float(offset),
                "Promotion": offset % 5 == 0,
            }
        )
        if include_second_store:
            rows.append(
                {
                    "Date": day,
                    "Store_ID": "S002",
                    "Product_ID": "P001",
                    "Units_Sold": float(offset + 100),
                    "Promotion": False,
                }
            )
    return pd.DataFrame(rows)


def test_feature_generation_has_calendar_lag_and_rolling_values():
    features = build_features(_daily_data(days=45))
    row = features.loc[features["Date"] == pd.Timestamp("2025-02-10")].iloc[0]

    assert tuple(column for column in FEATURE_COLUMNS if column in features.columns) == (
        *FEATURE_COLUMNS,
    )
    assert row["day_of_week"] == 0
    assert row["day_of_month"] == 10
    assert row["month"] == 2
    assert row["quarter"] == 1
    assert row["day_of_year"] == 41
    assert row["is_weekend"] == 0
    assert row["lag_1"] == 39
    assert row["lag_7"] == 33
    assert row["lag_14"] == 26
    assert row["lag_28"] == 12
    assert row["rolling_mean_7"] == pytest.approx(36.0)
    assert row["rolling_mean_14"] == pytest.approx(32.5)
    assert row["rolling_mean_28"] == pytest.approx(25.5)
    assert row["Units_Sold"] == 40
    assert features["Date"].is_monotonic_increasing
    assert features[["Date", "Store_ID", "Product_ID"]].notna().all().all()


def test_features_use_only_prior_sales_and_are_grouped_by_series():
    data = _daily_data(days=45, include_second_store=True)
    original = build_features(data)
    target_date = pd.Timestamp("2025-02-10")
    original_row = original.loc[
        (original["Date"] == target_date) & (original["Store_ID"] == "S001")
    ].iloc[0]
    changed = data.copy()
    changed.loc[
        (changed["Date"] == target_date) & (changed["Store_ID"] == "S001"),
        "Units_Sold",
    ] = 9000
    revised = build_features(changed)
    revised_row = revised.loc[
        (revised["Date"] == target_date) & (revised["Store_ID"] == "S001")
    ].iloc[0]
    revised_next = revised.loc[
        (revised["Date"] == target_date + pd.Timedelta(1, unit="D"))
        & (revised["Store_ID"] == "S001")
    ].iloc[0]
    other_store = original.loc[
        (original["Date"] == target_date) & (original["Store_ID"] == "S002")
    ].iloc[0]

    assert revised_row["lag_1"] == original_row["lag_1"]
    assert revised_row["rolling_mean_7"] == original_row["rolling_mean_7"]
    assert revised_row["Units_Sold"] == 9000
    assert revised_next["lag_1"] == 9000
    assert other_store["lag_1"] == 139


def test_missing_calendar_dates_are_filled_as_zero_sales():
    data = _daily_data(days=40)
    missing_date = pd.Timestamp("2025-01-21")
    data = data.loc[data["Date"] != missing_date]

    features = build_features(data)
    row = features.loc[features["Date"] == pd.Timestamp("2025-01-29")].iloc[0]

    assert row["rolling_mean_28"] == pytest.approx(sum(range(28)) / 28 - 20 / 28)


def test_feature_engineering_rejects_duplicate_daily_keys():
    data = _daily_data(days=30)
    data = pd.concat([data, data.iloc[[0]]], ignore_index=True)

    with pytest.raises(ValueError, match="unique daily product-store keys"):
        build_features(data)

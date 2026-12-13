# RetailIQ — Retail Sales Forecasting & Inventory Optimization

RetailIQ is a local academic demonstration that analyzes historical retail sales, recursively forecasts product-store demand with a Random Forest, and calculates inventory replenishment recommendations. It includes a Flask REST API, a six-page dashboard, and a persistent SQLite database.

RetailIQ uses a reproducible, programmatically generated synthetic retail dataset containing 36,550 daily sales records across 10 products and 5 stores, covering January 2024 to December 2025. The dataset is generated locally during project setup using a fixed random seed for reproducibility.

Model performance and inventory recommendations are intended for academic demonstration and do not represent real-world retail performance.

## Project Highlights

- 36,550 daily retail sales records
- 35,150 model-ready observations
- 10 products across 5 retail stores
- 7-day, 14-day, and 30-day demand forecasting
- Random Forest regression with chronological evaluation
- Approximately 19.9% lower test WAPE compared to the seasonal-naive baseline
- Automated inventory optimization across 50 product-store combinations
- Six-page interactive analytics dashboard
- 54 automated tests passed with zero failures
- Reproducible data generation and model training

## Current scope

Phases 1–11 are implemented and locally verified: retail CSV preprocessing (with a reproducible synthetic-data fallback), exploratory analysis, leakage-free feature engineering, chronological forecasting and evaluation, inventory optimization, SQLite persistence, a Flask REST API, and a responsive six-page dashboard.

## Problem statement and objectives

Retail teams need a reproducible way to understand historical sales and anticipate product-store demand when planning inventory. RetailIQ demonstrates that workflow using a modest machine-learning model and a transparent replenishment policy, while clearly distinguishing synthetic example data from operational evidence.

Objectives:

- Validate and summarize retail CSV data and preserve its source provenance.
- Forecast known product-store demand with leakage-free features and chronological evaluation.
- Compare Random Forest predictions with a seasonal-naive baseline using standard error metrics.
- Calculate inventory decision measures from actual model forecasts and editable inventory inputs.
- Expose the results through a documented local API and interactive dashboard.

## Main features and technology

- Reproducible synthetic data or real CSV import; data cleaning, aggregation, and EDA.
- Shifted rolling/lags by product-store, chronological training, recursive forecasts, saved metrics, and evaluation charts.
- Safety stock, reorder point, EOQ, inventory-position policy, SQLite history, and editable parameters.
- Batch optimization for every product-store inventory pair, with progress, per-pair failure reporting, a pre-save confirmation, and no stock mutation.
- Flask JSON/CSV endpoints and six responsive dashboard pages with local Chart.js/Lucide assets.

**Stack:** Python 3.12, Pandas, NumPy, scikit-learn `RandomForestRegressor`, Flask, SQLite (`sqlite3`), Joblib, HTML, CSS, JavaScript, Chart.js, Lucide, and Pytest. No Streamlit or external database server is used.

## Getting Started

### Prerequisites

- Python 3.12
- Git
- Windows (for the included startup script)

### 1. Clone the repository

```powershell
git clone https://github.com/Aniqa864/RetailIQ.git
cd RetailIQ
```

### 2. Create a virtual environment and install dependencies

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 3. Generate the dataset and train the model

```powershell
.\.venv\Scripts\python.exe -m src.data_pipeline
.\.venv\Scripts\python.exe -m src.features
.\.venv\Scripts\python.exe -m src.train_pipeline
```

### 4. Initialize the SQLite database

```powershell
.\.venv\Scripts\python.exe -m src.database
```

### 5. Launch the application

```powershell
.\start.bat
```

Open your browser and navigate to:

http://127.0.0.1:5000/

### 6. Run automated tests (optional)

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Generated datasets, trained models, evaluation reports, and the local SQLite database are intentionally excluded from version control. They can be reproduced using the commands above.

Once the initial setup is complete, subsequent launches only require running `start.bat`.

The dashboard uses locally stored Chart.js and Lucide assets and does not require external CDN access.

## Architecture

```mermaid
flowchart LR
    CSV["Retail CSV or reproducible synthetic source"] --> PIPE["Validation, cleaning and daily aggregation"]
    PIPE --> DAILY["Processed daily product-store sales"]
    PIPE --> EDA["EDA statistics and charts"]
    DAILY --> FEATURES["Calendar, lag and shifted rolling features"]
    FEATURES --> TRAIN["Chronological Random Forest and seasonal-naive evaluation"]
    TRAIN --> ARTIFACTS["Joblib model, schema, metrics and forecast reports"]
    DAILY --> API["Flask REST API"]
    ARTIFACTS --> API
    API <--> DB[("SQLite products, stores, inventory and recommendations")]
    API <--> UI["Responsive six-page dashboard"]
```

```mermaid
erDiagram
    PRODUCTS ||--o{ INVENTORY : has
    STORES ||--o{ INVENTORY : holds
    INVENTORY ||--|| INVENTORY_PARAMETERS : configures
    INVENTORY ||--o{ REPLENISHMENT_RECOMMENDATIONS : receives
    PRODUCTS {
        string product_id PK
        string product_name
        string category
    }
    STORES {
        string store_id PK
    }
    INVENTORY {
        string product_id PK, FK
        string store_id PK, FK
        int on_hand_stock
        int on_order_stock
        int backorders
        int lead_time_days
        float ordering_cost
        float annual_holding_cost_per_unit
        string sales_cutoff_date
    }
    INVENTORY_PARAMETERS {
        string product_id PK, FK
        string store_id PK, FK
        float service_level
        int demand_history_window_days
    }
    REPLENISHMENT_RECOMMENDATIONS {
        int recommendation_id PK
        string product_id FK
        string store_id FK
        string historical_reference_date
        float reorder_point
        float eoq
        int recommended_order_quantity
        string stock_status
    }
```

## Project structure

```text
Retail-forecasting/
├── app.py, start.bat, requirements.txt
├── data/                 # raw input and processed outputs (reproducible, git-ignored)
├── database/             # mutable local SQLite database (git-ignored)
├── docs/                 # API reference and final test report
├── models/               # generated Joblib model and schema artifacts
├── reports/              # generated metrics, predictions and evaluation charts
├── src/                  # data, features, training, forecasting, inventory, database, API
├── static/               # CSS, JavaScript and locally vendored browser libraries
├── templates/             # six Jinja dashboard pages
└── tests/                 # pytest suite; database tests use temporary files
```

## Data pipeline

Generate the deterministic synthetic dataset using the included data pipeline (seed `42`, dates `2024-01-01` through `2025-12-31`):

```powershell
.\.venv\Scripts\python.exe -m src.data_pipeline
```

To import a real CSV instead:

```powershell
.\.venv\Scripts\python.exe -m src.data_pipeline --input-csv path\to\retail.csv
```

CSV imports must contain `Date`, `Store_ID`, `Product_ID`, `Product_Name`, `Category`, `Units_Sold`, `Unit_Price`, `Promotion`, `Current_Stock`, `Lead_Time_Days`, `Ordering_Cost`, and `Annual_Holding_Cost`. Invalid dates are excluded, invalid or missing measures are repaired using valid-column medians (with documented safe defaults), exact duplicate rows are removed, and records are aggregated to daily store-product observations. The raw synthetic input is saved to `data/raw/`; daily data is saved to `data/processed/retail_sales_daily.csv`.

When a measure has no valid values to calculate a median from, safe defaults are `0` for units sold and current stock, and `1` for unit price, lead time, ordering cost, and annual holding cost. Missing labels become `UNKNOWN`, `Unknown Product`, or `Unknown` as appropriate; unrecognized promotion values become `false`. A file with no valid dates is rejected.

The fallback is generated data, not an external data source. It contains two years of daily records for five stores and ten products, with seeded noise, weekly and annual seasonality, holiday uplift, and promotional demand uplift. It is labelled synthetic in the saved data-quality report.

## Phase 1–3 outputs

- `data/raw/synthetic_retail_sales.csv` — reproducible raw synthetic input (created on a default run).
- `data/processed/retail_sales_daily.csv` — cleaned, daily product-store observations.
- `reports/data_quality_summary.json` — source and preprocessing counts.
- `reports/eda_statistics.json` — sales and revenue summaries.
- `reports/figures/` — daily/monthly trends, product/store/category comparisons, and seasonal/promotion charts.

These are generated when the pipeline runs; they are not populated with example or fabricated run metrics in this documentation.

### Dataset and source schema

The current source contains 36,550 daily product-store observations for five stores and ten products, covering 2024-01-01 through 2025-12-31. It was generated deterministically with seed 42 and labelled synthetic in the data-quality report. It is not a real retailer dataset or an external data source.

| Column | Meaning |
|---|---|
| `Date` | Observation date |
| `Store_ID` | Store identifier |
| `Product_ID` | Product identifier |
| `Product_Name` | Product display name |
| `Category` | Product category |
| `Units_Sold` | Units sold for that product-store-day |
| `Unit_Price` | Numeric unit price; source currency is unspecified |
| `Promotion` | Whether the product-store-day was promoted |
| `Current_Stock` | Demonstration on-hand stock snapshot |
| `Lead_Time_Days` | Supplier lead time in whole days |
| `Ordering_Cost` | Ordering cost in the source numeric currency unit |
| `Annual_Holding_Cost` | Per-unit annual holding cost in the same numeric currency unit |

Preprocessing validates the required schema, discards invalid dates, removes exact duplicate input rows, repairs missing or invalid measures using documented median/default handling, normalizes labels and promotion values, and aggregates to one daily record per product-store key. See `reports/data_quality_summary.json` after running the pipeline for the observed source and counts.

## Feature engineering (Phase 4)

After preparing the daily sales data, create the model feature dataset:

```powershell
.\.venv\Scripts\python.exe -m src.features
```

The feature builder sorts by date within each product-store series, fills absent calendar dates with zero sales, then creates day-of-week, day-of-month, month, quarter, day-of-year, weekend, promotion, and product/store identifier features. It creates target lags of 1, 7, 14, and 28 days; rolling means and sample standard deviations for 7, 14, and 28 days use shifted targets, so each row uses past demand only. Rows without a full 28 days of prior history are dropped. Categorical store/product identifiers are one-hot encoded in the fitted model pipeline with unknown categories ignored, keeping the inference schema consistent.

Output: `data/processed/retail_sales_features.csv` (35,150 usable rows from the existing 36,550-row dataset). The original raw and processed Phase 2 files are read but not regenerated.

## Forecast model (Phase 5)

Train once, evaluate, and create sample forecasts:

```powershell
.\.venv\Scripts\python.exe -m src.train_pipeline
```

The split is chronological by date: 70% training, 15% validation, 15% testing. The Random Forest has 50 trees, maximum depth 14, minimum leaf size 2, two parallel workers, and seed 42. A seasonal-naive baseline repeats the value from seven days earlier recursively. Validation and test metrics are calculated from recursive predictions; actual demand from inside a holdout is not fed back into predictions. Future promotions default to false, and holdout promotion labels are not used for forecasts. Predictions are clipped to non-negative values.

MAPE is calculated over non-zero actual observations (and is null if all actuals are zero); WAPE uses total absolute actual demand. The 28-day feature warm-up leaves 703 dates for splitting:

| Partition | Rows | Dates | Date range |
|---|---:|---:|---|
| Train | 24,600 | 492 | 2024-01-29–2025-06-03 |
| Validation | 5,250 | 105 | 2025-06-04–2025-09-16 |
| Test | 5,300 | 106 | 2025-09-17–2025-12-31 |

### Measured metrics

These are actual results from the generated synthetic dataset and are not claims about real retail demand.

| Split / model | MAE | RMSE | MAPE (%) | WAPE (%) | R² |
|---|---:|---:|---:|---:|---:|
| Validation — Random Forest | 3.6022 | 4.6160 | 35.2542 | 25.3395 | 0.6296 |
| Validation — Seasonal naive | 4.7789 | 6.3169 | 42.7830 | 33.6165 | 0.3063 |
| Test — Random Forest | 3.5644 | 4.8137 | 32.6774 | 25.7315 | 0.5880 |
| Test — Seasonal naive | 4.4494 | 5.8910 | 38.6249 | 32.1206 | 0.3830 |

The single Random Forest fit took 4.17 seconds in the current environment. For sample product `P001` at store `S001`, forecasts start on 2026-01-01. The saved forecast totals are 135.781 units (7 days), 273.930 (14 days), and 593.413 (30 days). Individual daily values are in the forecast CSVs.

### Model outputs

- `models/retail_rf_pipeline.joblib` — fitted preprocessing and estimator, feature schema, and metadata.
- `models/feature_schema.json` and `models/model_metadata.json` — readable schema and training metadata.
- `reports/model_metrics.json` — measured validation/test metrics and split details.
- `reports/test_predictions.csv` and `reports/feature_importance.csv`.
- `reports/figures/model_actual_vs_predicted.png`
- `reports/figures/model_baseline_comparison.png`
- `reports/figures/model_feature_importance.png`
- `reports/figures/model_residual_distribution.png`
- `reports/figures/sample_30_day_forecast.png`
- `data/processed/forecasts/forecast_P001_S001_{7,14,30}_day.csv`

Focused and full test command:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

The final expanded suite contains 54 passing tests; see the final verification section below.

## Inventory optimization (Phase 6)

Run the end-to-end inventory demonstration using the saved Random Forest model and current persisted inventory:

```powershell
.\.venv\Scripts\python.exe -m src.inventory_demo
```

Select another known pair with `--product-id P002 --store-id S003`. The module loads inventory parameters from SQLite, forecasts exactly the selected combination's supplier lead time with `forecast_demand()`, calculates the recommendation, saves it, and prints the result. It uses no hardcoded demand forecast. The engine is also callable directly through `src.inventory.optimize_inventory()`.

### Formulas and assumptions

- **Demand history:** Use the latest configured calendar window (default 90 days through the sales cutoff date). Missing product-store dates in that window are treated as zero-demand days. Demand variability is the sample standard deviation (`ddof=1`) of daily units.
- **Safety stock:** `Z × daily_demand_std_dev × sqrt(lead_time_days)`, with Z = 1.2816 (90%), 1.6449 (95%), or 2.3263 (99%). The per-pair default service level is 95%.
- **Lead-time demand:** Sum the existing model's recursive daily predictions for exactly `lead_time_days`; it does not depend on a 7/14/30-day dashboard horizon. Forecast dates start the day after the historical cutoff. No future promotions are assumed unless supplied.
- **Reorder point:** `forecasted_lead_time_demand + safety_stock`.
- **Annual demand:** `mean daily demand in the configured historical window × 365`. This simple trailing-window annualization does not model growth or future seasonality beyond what the forecast captures for the lead-time requirement.
- **EOQ:** `sqrt((2 × annual_demand × ordering_cost) / annual_holding_cost_per_unit)`. Both costs use the same currency units as the source data; the synthetic dataset defines no real currency. Costs must be finite and positive. Zero annual demand yields EOQ zero.
- **Inventory position:** `on_hand_stock + on_order_stock - backorders`. On-order stock and backorders default to zero.
- **Continuous-review policy:** Order only when inventory position is at or below reorder point. The order-up-to target is `reorder_point + EOQ`; the whole-unit recommendation is `ceil(max(EOQ, target - inventory_position, 0))`. Otherwise, recommend zero. This covers EOQ and any shortage/backorders needed to reach the target.
- **Days of stock:** `on_hand_stock / forecasted_average_daily_demand` over the lead-time forecast. Zero average forecast demand returns JSON `null`.
- **Status thresholds:** `Out of Stock` when on-hand is zero (takes precedence); otherwise `Reorder Required` when inventory position is at/below reorder point; `Healthy Stock` when position is above reorder point and at/below the order-up-to target; `Overstock` when position exceeds that target.

The historical demand window defaults to 90 days and is configurable per product-store record. Lead time must be a whole number from 1 to 365 days; inventory quantities must be non-negative whole units.

## SQLite database (Phase 7)

Initialize the persistent database from the existing processed CSV:

```powershell
.\.venv\Scripts\python.exe -m src.database
```

Default location: `database/retailiq.sqlite3`. Initialization is repeatable and inserts missing records only; it does not overwrite existing inventory or parameter edits. Initial stock, lead time, and costs come from each product-store's latest dataset row; on-order stock and backorders start at zero. Current initial records are labelled **Synthetic demonstration inventory**.

Tables:

- `products` — product ID primary key, name, category, creation timestamp.
- `stores` — store ID primary key and creation timestamp.
- `inventory` — one row per product-store composite key; on-hand/on-order/backorder quantities, lead time, costs, source label, historical `sales_cutoff_date`, and separate creation/update timestamps.
- `inventory_parameters` — one row per pair with supported service level and historical demand-window length.
- `replenishment_recommendations` — append-only recommendation metrics, explanation, serialized structured result, actual database creation timestamp, and separate historical cutoff/forecast dates.

SQLite foreign-key checks are enabled on every database connection. `src.database` exposes product/store/inventory queries, pair filtering, stock/cost updates, parameter updates, and recommendation save/history functions. SQL values are parameterized and writes use transactions.

The dataset's historical reference date is **2025-12-31**. Model-generated inventory forecasts therefore start **2026-01-01**; these are forecasts from a historical cutoff, not current live forecasts. Database update/creation times and recommendation `generated_at_utc` use the actual system clock and are stored separately.

### Verified demonstration result

The current initialization contains 10 products, 5 stores, 50 inventory records, and 50 parameter records. One real-model recommendation was saved for `P001` / `S001`:

- Historical reference: 2025-12-31; forecast start: 2026-01-01; lead time: 2 days.
- Lead-time forecast demand: 39.66 units; safety stock: 12.29; reorder point: 51.95.
- Estimated annual demand: 6,282.06; EOQ: 932.88; inventory position: 158.
- Days of stock: 7.97; status: Healthy Stock; recommended order: 0 units.
- The result and its synthetic-demo source label are persisted in the SQLite recommendation history.

## Flask API (Phase 8)

Start the application from the project root:

```powershell
.\.venv\Scripts\python.exe app.py
```

Open `http://127.0.0.1:5000/`. The default bind is loopback-only. Startup loads the existing daily CSV, saved Joblib model, and measured model-metrics JSON once; it does **not** retrain, regenerate data, or initialize/overwrite the SQLite database. If the database is absent, initialize it explicitly with `.\.venv\Scripts\python.exe -m src.database`.

All JSON API successes use `{"success": true, "data": ...}`. JSON failures use `{"success": false, "error": {"code": ..., "message": ...}}`; the analytics export endpoint returns a downloadable CSV. Missing model, metrics, historical sales, and database are reported as unavailable rather than replaced with fake results.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/health` | Database, data, model, and metrics readiness plus historical cutoff. |
| GET | `/api/products` | Persisted product identifiers and labels. |
| GET | `/api/stores` | Persisted store identifiers. |
| GET | `/api/overview` | Historical sales KPIs, trends, top products/categories/stores, and evidence-backed inventory alerts. Unoptimized pairs are explicitly counted as not evaluated. |
| GET | `/api/analytics` | Filtered historical totals and daily/monthly, product, store, category, and promotion comparisons. Optional query parameters: `start_date`, `end_date` (`YYYY-MM-DD`), `product_id`, `store_id`, and `category`. |
| GET | `/api/analytics/export` | CSV export using the same analytics filters. |
| GET | `/api/sales-history?product_id=P001&store_id=S001` | Historical units, price, calculated revenue, and promotion flags for one existing series. Optional date filters use the same format as analytics. |
| POST | `/api/forecast` | Recursive per-pair forecast. JSON body: `product_id`, `store_id`, and `horizon` (`7`, `14`, or `30`); optional `future_promotions` is a date-keyed JSON object. |
| GET | `/api/inventory` | Persisted inventory with optional `product_id`, `store_id`, `q`, and `status` filters. Status is sourced from a recommendation only while its stored inventory inputs still match; otherwise it is `Not evaluated` (except directly observed zero on-hand stock). |
| POST | `/api/inventory/update` | Persist stock/cost/lead-time inputs and service-level/history-window parameters. Body requires `product_id` and `store_id` plus one or more editable fields. |
| POST | `/api/inventory/optimize` | Run the actual saved model and inventory engine for the selected pair. Body requires `product_id` and `store_id`. `save_recommendation` defaults to `false`; set it to `true` to append the result to SQLite history. No inventory quantity is automatically changed. |
| POST | `/api/inventory/optimization-batches` | Start a temporary bulk recommendation batch for inventory-wide optimization. |
| POST | `/api/inventory/optimization-batches/complete` | Save or discard the successfully calculated batch after explicit user confirmation. Saving never modifies stock quantities. |
| GET | `/api/inventory/recommendations` | Recent saved recommendations; optional `product_id`, `store_id`, and `limit` (1–1000). |
| GET | `/api/model-performance` | Persisted validation/test metrics, model metadata, and links to saved evaluation charts. |
| GET | `/api/model-performance/charts/<filename>` | One of the five saved evaluation images. |

See [docs/API_REFERENCE.md](docs/API_REFERENCE.md) for all parameters, response shapes, error codes, and Windows request examples.

Forecasts are generated only for known product-store series and use the persisted model and the historical data through **2025-12-31**. Future promotions default to false. Thus the included sample begins **2026-01-01** and is a historical-cutoff demonstration, not a current live forecast.

The app factory and route modules are `src/webapp.py`, `src/api.py`, and `src/views.py`. The application caches the static overview response briefly and caches identical forecasts; inventory changes invalidate the overview cache. Data/model/metrics loading errors are logged and surfaced by health and relevant endpoints.

## Dashboard (Phase 9)

The responsive HTML/CSS/JavaScript dashboard has six navigation pages:

- **Overview** — historical revenue/units/product/store KPIs, monthly trend, category revenue, inventory-status coverage, and stock alerts. The dashboard does not forecast every inventory pair to fill missing status data.
- **Sales Analytics** — date, product, store, and category filters; historical daily trend; product/store/category comparisons; promotion comparison; filtered CSV download.
- **Demand Forecasting** — product/store/horizon selection (7/14/30 days), actual-vs-forecast chart, daily table, and forecast CSV download.
- **Inventory Management** — persisted inventory filters/search, editable stock/cost/lead-time/service-level inputs, per-pair saved-model optimization, displayed calculations, and recommendation history. Saving is explicit and does not place an order or modify stock.
- **Bulk inventory optimization** — evaluates all persisted product-store pairs with visible progress, summarizes calculated stock statuses and pair failures, and asks before saving successful recommendations. A failed pair does not stop the rest; saving refreshes inventory/history and invalidates the Overview cache without changing stock.
- **Model Performance** — measured Random Forest and seasonal-naive validation/test metrics plus the five saved evaluation charts.
- **About Project** — architecture, formulas, team, data provenance, and limitations.

Chart.js and Lucide are pinned local distributions in `static/vendor/`; the corresponding official license texts are included alongside them. Fonts use system fallbacks. The dashboard assets therefore do not require a third-party network connection. The app has no authentication or production deployment configuration and is intended for local academic demonstration.

## Phase 8–9 verification

Run the full test suite (existing data/model/inventory/database tests plus Flask route/API tests):

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

At the Phase 9 checkpoint, 49 tests passed. The final Phase 10–11 suite has since been expanded and rerun; see the verification section below. API/page tests use temporary SQLite databases, and the real-model integration tests do not alter the persistent demonstration database.

## Clone, regenerate artifacts, and run

Generated datasets, fitted model/report files, and the mutable SQLite database are excluded by `.gitignore`; they are not deleted from the current workspace. After cloning:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m src.data_pipeline
.\.venv\Scripts\python.exe -m src.features
.\.venv\Scripts\python.exe -m src.train_pipeline
.\.venv\Scripts\python.exe -m src.database
.\start.bat
```

The first three pipeline commands reproduce the seeded synthetic data, feature dataset, fitted model, metrics, and evaluation reports. To use real data instead, supply a valid CSV with the documented 12-column schema to `src.data_pipeline`; keep private/raw retail data out of source control. The model training command performs one 50-tree fit and can take several seconds. The Flask startup script does not train, generate data, initialize, or reset the database; it checks for missing artifacts and prints the relevant setup commands.

## Team Contributions

| Member | Contribution |
|---|---|
| Aniqa Sayeed | Synthetic data generation, data preprocessing, and exploratory data analysis, machine learning |
| Sweety Pandey | Feature engineering, machine learning model training, and performance evaluation |
| Shifa | Inventory optimization, Flask API development, and frontend integration |

**Institution:** Accurate Institute of Management and Technology

## Limitations and future improvements

- The available dataset is reproducible synthetic data, not an external or operational retail dataset. Reported metrics and forecasts are therefore illustrative only and should not guide purchasing decisions.
- Missing dates inside a product-store series are assumed to mean zero sales. A true data outage would need to be identified before relying on that assumption.
- Future promotions default to no promotion. Explicit schedules can be passed to `forecast_demand()` as `future_promotions={"2026-01-03": True}` (date applies to the selected pair), or keyed by `(store_id, product_id, "YYYY-MM-DD")` for pair-specific events. No promotion plan is inferred.
- Forecasting supports existing product-store combinations with sufficient historical data. Unseen combinations and series with less than 28 calendar days of history are not forecastable.
- The model is a modest single Random Forest configuration; no broad hyperparameter search or production monitoring has been implemented.
- Inventory replenishment estimates use synthetic stock snapshots, a trailing historical window, and a simple review policy. Currency units are unspecified by the source data, and the annual-demand estimate assumes a 365-day year.
- Authentication, authorization, production deployment, and real retailer data governance are outside this prototype's scope. Although the default server binds to loopback with debug disabled, do not expose this development application to a network.
- A Joblib model artifact is executable serialization: only load artifacts generated by this project or another source you trust.

Future improvements include validation on operational retailer data, explicit missing-data/outage detection, richer promotion calendars, model monitoring and retraining policies, configurable inventory service objectives, authentication/authorization, and production-grade deployment.

## Final validation and references

Final automated run: **54 passed, 0 failed** with `.\.venv\Scripts\python.exe -m pytest -q`. The audit verified 36,550 daily rows, 35,150 complete feature rows, the expected saved feature schema, actual metric artifacts, and reproducible non-negative 7/14/30-day forecasts after the 2025-12-31 cutoff. The existing model was loaded, not retrained.

The measured final test metrics are in the table above. A fresh app factory start took 0.144 seconds in this environment; direct saved-model forecasts took 0.443 seconds (7 days), 0.574 seconds (14 days), and 0.816 seconds (30 days). API startup loads the saved model once per app instance and reuses it for subsequent requests.

Browser verification covered all six routes and navigation links, analytics filters and empty state, forecast horizons and CSV generation, inventory edits, and evaluation images. The bulk optimization flow was verified using a temporary SQLite database: all 50 pairs completed and were saved after confirmation; statuses were 27 Reorder Required, 21 Healthy Stock, 2 Overstock, and 0 Out of Stock. Inventory quantities were unchanged, and the refreshed Overview showed all 50 pairs evaluated with its charts rendered. At 390×844, the document did not overflow horizontally and the overview chart resized. Chart.js and Lucide rendered with all HTTPS requests blocked; no external resources were requested. The Windows startup script launched the application successfully with debug disabled.

## Additional Documentation

- [API Reference](docs/API_REFERENCE.md) — REST API endpoints, request parameters, and response examples.
- [Test Report](docs/TEST_REPORT.md) — Automated testing, browser verification, and system validation.
- [Project Status](PROJECT_STATUS.md) — Development phases, implementation details, and final verification.

Generated datasets, trained models, reports, credentials, and mutable SQLite files are excluded from version control to maintain a clean and reproducible repository.

The project remains an academic local demonstration rather than a production deployment.

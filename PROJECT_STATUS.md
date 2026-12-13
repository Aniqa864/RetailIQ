# RetailIQ project status

Institution: Accurate Institute of Management and Technology  
Team: Aniqa Sayeed, Sweety Pandey, Shifa

## Phase 1 — Project structure

Status: Complete. The requested directories and root-level starter files are present.

## Phase 2 — Data import, generation, and preprocessing

Status: Complete. CSV imports validate the required 12-column schema; the deterministic fallback uses seed 42. Cleaning handles duplicate rows, invalid dates, missing/invalid numeric values, incomplete labels, and promotion values, then aggregates to daily product-store records.

Verified output: 36,550 rows covering 2024-01-01 through 2025-12-31, across five stores and ten products. The source is explicitly labelled synthetic; no external retail data was present in the workspace.

## Phase 3 — Exploratory data analysis

Status: Complete. Saved sales/revenue statistics and six charts covering daily and monthly trends, products, stores, categories, seasonality, and promotions.

Verified observed summary: 534,312 units and 3,663,135.40 calculated revenue in the synthetic dataset. These are descriptive statistics for generated data, not real-world results or model metrics.

## Phase 4 — Feature engineering

Status: Complete. Saved 35,150 model-ready rows to `data/processed/retail_sales_features.csv` from the existing daily dataset (not regenerated). Features include calendar variables, product/store identifiers, promotion, demand lags (1/7/14/28 days), and shifted rolling means/sample standard deviations (7/14/28 days). The first 28 days per series are excluded. Fitted one-hot preprocessing is persisted with the model.

## Phase 5 — Demand forecasting

Status: Complete. One RandomForestRegressor fit (50 trees, depth 14, two workers) was evaluated against a recursive seasonal-naive baseline using chronological date splits. Validation/test forecasts were recursive and did not use actuals from within the holdout. Future promotions default to false.

| Partition | Rows | Random Forest MAE | RF RMSE | RF MAPE | RF WAPE | RF R² | Naive MAE | Naive RMSE | Naive MAPE | Naive WAPE | Naive R² |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Validation | 5,250 | 3.6022 | 4.6160 | 35.2542% | 25.3395% | 0.6296 | 4.7789 | 6.3169 | 42.7830% | 33.6165% | 0.3063 |
| Test | 5,300 | 3.5644 | 4.8137 | 32.6774% | 25.7315% | 0.5880 | 4.4494 | 5.8910 | 38.6249% | 32.1206% | 0.3830 |

Training duration: 4.17 seconds for the single fit in the current environment. Sample `P001`/`S001` forecasts begin 2026-01-01; totals are 135.781 (7 days), 273.930 (14 days), and 593.413 (30 days). These are synthetic-data results and are not real-world performance claims.

## Phase 6 — Inventory optimization

Status: Complete. `src/inventory.py` uses saved-model recursive demand predictions over the exact lead time, a 90-day per-pair history window by default, sample daily-demand standard deviation, configurable 90/95/99% service levels, and a 365-day annualized mean-demand estimate. It calculates safety stock, reorder point, EOQ, inventory position, whole-unit order quantity, days of stock, status, and a result-based explanation. The continuous-review target is reorder point plus EOQ; orders trigger at or below reorder point.

Verified real-model sample for P001/S001: historical cutoff 2025-12-31; forecast begins 2026-01-01; lead time 2 days; lead-time forecast demand 39.66; safety stock 12.29; reorder point 51.95; EOQ 932.88; inventory position 158; days of stock 7.97; Healthy Stock; recommended order 0. The forecast date is historical, not a live forecast.

## Phase 7 — SQLite persistence

Status: Complete. The persistent `database/retailiq.sqlite3` database has products, stores, inventory, inventory_parameters, and replenishment_recommendations tables with keys, checks, timestamps, and enabled foreign keys. Initialization uses the latest existing product-store stock rows and `INSERT OR IGNORE` so repeated initialization does not overwrite edits. Initial stock is labelled synthetic demonstration inventory.

Verified persistent counts: 10 products, 5 stores, 50 inventory records, 50 parameter records, and 1 saved recommendation. A fresh process read back the stock, cutoff date, source label, and recommendation.

## Phase 8 — Flask REST API

Status: Complete. Added an application factory and modular Flask routes. Implemented the requested health, product, store, overview, analytics, sales-history, forecast, inventory, inventory-update, inventory-optimization, and model-performance endpoints, plus filtered CSV export and saved-chart routes. JSON responses use a consistent success/data or error/code/message shape; query and request inputs are validated. The API uses the existing SQLite database, historical CSV, saved Joblib pipeline, and actual `reports/model_metrics.json`.

The app loads data/model/metrics once at startup and performs no training, data generation, or database seeding. Inventory recommendations are saved only when `save_recommendation: true` is explicitly supplied; updating inventory requires the separate update endpoint. Forecast responses identify the 2025-12-31 historical cutoff and January 2026 forecast dates. An overview cache is invalidated on inventory edits and saved recommendations; identical forecasts are briefly cached.

## Phase 9 — Responsive dashboard

Status: Complete. Added Overview, Sales Analytics, Demand Forecasting, Inventory Management, Model Performance, and About Project pages. Implemented API-backed filters, comparisons, charts, forecasting selectors/table/CSV export, editable SQLite inventory, per-pair and confirmed bulk model optimization, actual baseline metrics, evaluation charts, loading/error/empty states, and mobile navigation. Synthetic provenance and the historical forecast cutoff are visible throughout.

Browser verification confirmed all six pages render, filter controls update analytics, CSV export responds as an attachment, the saved model generates a 7-day `P001`/`S001` forecast (135.8 forecast units, Jan 1–7 2026), inventory edit/optimization dialogs work, model metrics/charts load, and the mobile menu navigates at a 390px viewport. The inventory optimization was viewed but not saved in the production database.

## Phase 10 — Final testing and validation

Status: Complete. The final audit verified the existing data, model, inventory, database, API, and dashboard without regenerating the dataset, retraining the model, or resetting the production database.

- Data: 36,550 daily rows, all 12 expected columns, zero missing values, zero duplicate daily keys, chronological ordering, 50 product-store pairs, and synthetic-source labelling. The 35,150-row feature file has no missing feature/target values; spot checks and automated tests cover shifted rolling features, chronological order, and product-store grouping.
- Model: the saved Joblib pipeline loads and has the expected 19-column inference schema. Recomputed holdout metrics match `reports/model_metrics.json`. The saved sample forecasts and direct model forecasts are non-negative, have the requested lengths (7/14/30), and begin 2026-01-01 after the 2025-12-31 historical cutoff. The model was not retrained.
- Inventory and database: formula, zero-demand, validation, and no-auto-stock-change behaviors passed tests. SQLite foreign-key checks report no violations. At the final read, the production database had 10 products, 5 stores, 50 inventory rows, 50 parameter rows, and 2 recommendations; `P001`/`S001` remains at 158 on-hand units. The additional `P002`/`S001` recommendation appeared during this work and was left untouched because its origin could not be established.
- API security and reliability: readiness and missing-artifact responses no longer disclose local paths or exception text; server logs retain diagnostics. Mixed inventory/parameter updates now validate and commit atomically. Tests cover malformed JSON, missing parameters, invalid pairs, SQL-injection-like filters, unavailable data/model/metrics/database, safe errors, and one-time model loading per app instance.
- Offline assets: Chart.js 4.4.7 and Lucide 0.468.0 are served from `static/vendor/` with their upstream license texts. Google Fonts CDN links were removed in favor of system fonts. Browser automation blocked HTTPS requests; charts and icons still rendered and no external resources were requested.
- Performance measured in this environment: app factory startup 0.144 seconds; direct forecast duration 0.443 seconds (7 days), 0.574 seconds (14 days), and 0.816 seconds (30 days). API startup loads the model once and reuses it.
- Browser: all six pages and navigation links were visited; analytics filters, empty/error/loading states, both CSV-generation flows, 7/14/30-day forecasts, inventory edits and saved recommendations were exercised. Bulk optimization evaluated and saved all 50 pairs in a temporary database after confirmation (27 Reorder Required, 21 Healthy Stock, 2 Overstock); stock was unchanged, and the Overview showed all pairs evaluated with three charts. Inventory browser edits used a temporary database. All five saved performance-chart images loaded. At 390×844, there was no horizontal document overflow, mobile navigation worked, and the overview chart resized. No unexpected console errors, page errors, or failed requests occurred; one console response error was intentionally produced by the mocked 503 UI error-state test.
- Windows startup: `start.bat --port 5078` launched successfully with debug mode off and `/api/health` returned healthy.

Final automated result: **54 passed, 0 failed** in 13.01 seconds with `.\.venv\Scripts\python.exe -m pytest -q`. Test categories cover data/EDA (6), feature engineering (4), forecasting/model evaluation (7), inventory (12 including parameterized validation cases), SQLite (7), and Flask/API/UI (18).

## Phase 11 — Final documentation and reproducibility

Status: Complete. README now includes the project problem/objectives, features and stack, architecture and ER diagrams, data schema and source, preprocessing and feature methodology, measured model metrics and baseline, inventory policy/formulas, database schema, API summary, Windows setup and commands, artifact reproduction, limitations, future improvements, and team contributions. Added `docs/API_REFERENCE.md`, `docs/TEST_REPORT.md`, and `start.bat`.

The `.gitignore` excludes virtual environments, caches, secrets, private raw data, reproducible generated data/model/report files, temporary browser exports, and mutable SQLite files.

The project source code, frontend assets, automated tests, and documentation are maintained in the RetailIQ GitHub repository. Generated artifacts remain reproducible through the documented setup pipeline.

## Final verification commands

- `.\.venv\Scripts\python.exe -m pytest -q` — **54 passed, 0 failed** in 13.01 seconds.
- `.\.venv\Scripts\python.exe -m py_compile app.py src\api.py src\database.py src\webapp.py src\views.py tests\test_api.py tests\test_database.py` — passed.
- PowerShell `node --check` for every `static\js\*.js` file and both vendored JavaScript files — passed.
- `.\.venv\Scripts\python.exe -m pip check` — no broken requirements found.
- Read-only data/model/database audit and Flask test-client/browser checks — passed; no production data/model/database regeneration or reset.
- `.\start.bat --port 5078` and `GET /api/health` — startup smoke test passed.

## Known limitations

Sales and initial stock are synthetic; currency units are unspecified. Missing dates are treated as zero sales, annual demand is trailing-window mean multiplied by 365, and future promotions default to none. January 2026 forecast dates are historical-cutoff demonstrations, not live forecasts. The model is a modest single Random Forest configuration. Authentication, authorization, production deployment, and real retailer data governance are outside the prototype scope. See README and `docs/TEST_REPORT.md` for details.

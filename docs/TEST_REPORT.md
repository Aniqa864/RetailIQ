# RetailIQ Final Test Report

## Scope and preservation

Final validation covered Phases 10–11 without regenerating the existing dataset, retraining the saved model, or resetting the production database. Automated database tests and the bulk browser run used temporary SQLite files. The production database currently has 10 products, 5 stores, 50 inventory records, 50 parameter records, and 2 recommendations; `P001`/`S001` still has 158 on-hand units. A `P002`/`S001` recommendation appeared during this work and was left untouched because its origin could not be established.

## Automated test results

Command:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

**54 passed, 0 failed, 0 errors, 0 skipped** in 13.01 seconds.

| Test category | Cases | Result |
|---|---:|---|
| Data preprocessing and EDA | 6 | Passed |
| Feature engineering and leakage/grouping | 4 | Passed |
| Chronological split, model loading, recursive forecasts, metrics | 7 | Passed |
| Inventory calculations, edge cases, and model integration | 12 | Passed |
| SQLite schema, persistence, idempotency, and recommendations | 7 | Passed |
| Flask routes, API validation, security errors, bulk inventory workflow, and browser app loading | 18 | Passed |
| **Total** | **54** | **54 passed / 0 failed** |

Focused checks also passed:

- `.\.venv\Scripts\python.exe -m pytest -q tests\test_api.py -k bulk` — 2 passed.
- `.\.venv\Scripts\python.exe -m py_compile app.py src\api.py src\database.py src\webapp.py src\views.py tests\test_api.py tests\test_database.py` — passed.
- `node --check` on every `static\js\*.js` file and both vendored JavaScript files — passed.
- `.\.venv\Scripts\python.exe -m pip check` — no broken requirements found.

## Data, model, inventory, and database checks

- Daily sales: 36,550 rows; 12-column required schema; 2024-01-01–2025-12-31; zero missing values and duplicate daily keys; chronological; five stores, ten products, and 50 product-store pairs. Data-quality metadata identifies it as synthetic.
- Feature dataset: 35,150 rows; no missing feature/target values; sorted by date. The saved feature schema matches the fitted model's 19 inference columns. Automated tests verify shifted rolling features use only past target values and grouping does not cross product-store boundaries.
- Model and metrics: the saved Joblib model loaded successfully. Recomputed holdout metrics match the saved JSON. No training was run as part of this final audit.
- Forecasts: saved and direct forecasts return exactly 7, 14, and 30 non-negative rows; all begin 2026-01-01 after the 2025-12-31 historical cutoff. Future promotions default to false.
- Inventory: formula, zero-demand, zero-stock, invalid-input, and no-automatic-stock-change tests passed. A recommendation save appends history but does not update stock.
- SQLite: foreign-key enforcement is enabled; `PRAGMA foreign_key_check` reports no violations. Initialization idempotency and preservation of user edits are tested with temporary databases.
- API security: invalid IDs and injection-like filter input return controlled JSON errors. Missing files and internal exceptions do not reveal local paths or tracebacks. A combined inventory/parameter update now validates and commits atomically; the test verifies that invalid parameters cannot leave a partial stock change.

### Actual saved test metrics

These are synthetic-data holdout measurements from the persisted evaluation artifact, not operational retailer accuracy claims.

| Test model | MAE | RMSE | MAPE (%) | WAPE (%) | R² |
|---|---:|---:|---:|---:|---:|
| Random Forest | 3.5644 | 4.8137 | 32.6774 | 25.7315 | 0.5880 |
| Seasonal naive | 4.4494 | 5.8910 | 38.6249 | 32.1206 | 0.3830 |

## Browser verification

Integrated browser automation checked desktop (1440×1000) and mobile (390×844) layouts.

- All six pages rendered, and each of the six sidebar navigation links opened its expected page.
- Overview showed historical KPIs and three Chart.js charts. Sales Analytics showed four charts; all five saved model-performance PNG charts loaded.
- Analytics product/store/category/date filters returned 604 units for `P001`/`S001` in December 2025. The empty state displayed for a 2026 date range with no matching history.
- Analytics CSV generation produced a `text/csv` payload with the expected 13-column header and 31 filtered data rows. Forecast CSV generation produced the expected three-column header and 30 rows.
- Forecast UI returned 7-, 14-, and 30-day results for `P001`/`S001`, all starting 2026-01-01; charts rendered for each horizon.
- Bulk optimization evaluated all 50 product-store pairs with visible progress. After the confirmation was accepted, all 50 recommendations were saved in the temporary database: 27 Reorder Required, 21 Healthy Stock, 2 Overstock, and 0 Out of Stock. Every on-hand quantity remained unchanged. The refreshed Overview showed 50 evaluated pairs and three rendered charts.
- Inventory edit persisted a temporary-database change from 158 to 161 on-hand units along with a 99% service-level and 120-day history-window update. A saved model recommendation appeared in history, and stock remained 161 after saving.
- Search empty state, forecast loading/result states, inventory modal controls, recommendation saving, refresh controls, and a mocked overview API error state were exercised.
- No horizontal document overflow was measured at the mobile viewport. Mobile navigation opened and navigated; the overview chart resized with the viewport.
- No unintentional console errors, page errors, or failed requests occurred. One console response error was expected from the deliberately mocked HTTP 503 used to test the error message.

The browser automation validates Blob contents and CSV headers/row counts; the integrated browser did not expose a native download-completion event to the test harness. The API export endpoint and browser-side CSV generation were both verified.

## Offline assets and performance

- Chart.js 4.4.7 and Lucide 0.468.0 are locally served from `static/vendor/`; their upstream license texts are included. Google Fonts CDN links were replaced by system fonts.
- Browser tests blocked all HTTPS requests. Both libraries still loaded from the local app, Chart.js rendered charts, Lucide rendered icons, and no external resources were requested. This verifies frontend asset independence from internet access; the local Flask server is still required.
- Measured application factory startup: **0.144 s**.
- Measured direct forecasts: **0.443 s (7 days), 0.574 s (14 days), 0.816 s (30 days)**.
- Model loading is performed once per application instance and is reused for requests; an automated test covers repeated forecast requests.
- `start.bat --port 5078` launched the app with debug mode off; `/api/health` returned healthy.

## Issues discovered and fixes

1. `/api/health` exposed a local database path and raw exception details; missing data/model/metrics responses also echoed loader exceptions. Responses now contain availability information and generic messages, while detailed exceptions remain in server logs.
2. `.gitignore` did not protect secrets, raw local data, generated artifacts, temporary exports, or mutable SQLite files. Ignore rules now cover these paths without deleting any local artifacts.
3. Inventory updates that included both stock fields and invalid parameters could partially write stock before returning a 400. Validation and both table updates now occur atomically.
4. Browser export verification generated a 31-row `retailiq_filtered_sales.csv` and 7-/30-day forecast CSVs in the workspace root. Their columns, dates, and row counts were confirmed, then the temporary exports were removed; analytics and forecast export filename patterns are now ignored by Git.

No confirmed visual overlap, horizontal overflow, failed application request, or chart-rendering defect required a dashboard redesign.

## Remaining limitations

- The dataset and initial inventory are synthetic; results require validation with real operational data.
- Browser coverage used the integrated browser on one desktop/mobile emulation environment, not physical devices or multiple browser engines.
- Offline verification covers frontend assets with the local Flask app running; it does not make the application itself usable without its server.
- Authentication, authorization, production deployment, monitoring, and real retailer data governance are outside this prototype's scope.
- The saved January 2026 forecasts are historical-cutoff demonstrations, not live forecasts.

## Repository status

Git was initialized locally because the workspace did not previously contain a repository. No remote was configured, and no commit or push was created.

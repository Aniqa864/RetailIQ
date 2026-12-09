# RetailIQ API Reference

The local Flask app serves its JSON API below `/api`. Successful JSON responses use:

```json
{"success": true, "data": {}}
```

Errors use a stable envelope and do not include server tracebacks or local artifact paths:

```json
{"success": false, "error": {"code": "invalid_request", "message": "horizon must be one of 7, 14, or 30 days."}}
```

The API has no authentication and is intended for loopback-only academic demonstration. The default development server binds to `127.0.0.1`. Do not expose it to an untrusted network.

## Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/health` | Readiness of the database, historical dataset, saved model, and metrics. |
| `GET` | `/api/products` | Product IDs, names, categories, and creation timestamps from SQLite. |
| `GET` | `/api/stores` | Store IDs and creation timestamps from SQLite. |
| `GET` | `/api/overview` | Historical KPIs, monthly totals, product/category/store summaries, and current evidence-backed inventory alerts. |
| `GET` | `/api/analytics` | Filter and aggregate historical sales. |
| `GET` | `/api/analytics/export` | Download the filtered records from `/api/analytics` as CSV. |
| `GET` | `/api/sales-history` | Sales, prices, calculated revenue, and promotion flags for one product-store pair. |
| `POST` | `/api/forecast` | Recursive demand forecast for a known product-store pair. |
| `GET` | `/api/inventory` | Current inventory, parameter, and matching saved recommendation data. |
| `POST` | `/api/inventory/update` | Persist stock/cost/lead-time and inventory-parameter edits. |
| `POST` | `/api/inventory/optimize` | Calculate inventory recommendations using the saved model; saving is opt-in. |
| `POST` | `/api/inventory/optimization-batches` | Create a temporary run for evaluating multiple inventory pairs. |
| `POST` | `/api/inventory/optimization-batches/complete` | Save or discard the calculated batch after confirmation. |
| `GET` | `/api/inventory/recommendations` | Retrieve saved recommendation history. |
| `GET` | `/api/model-performance` | Saved validation/test metrics, model metadata, and evaluation chart URLs. |
| `GET` | `/api/model-performance/charts/<filename>` | Return one of the allowlisted saved evaluation charts as PNG. |

### Health and catalog

`GET /api/health` returns `status` (`healthy` or `degraded`) and a `components` object. Each component has an `available` boolean; historical sales also reports its row count and cutoff date when loaded, and the model reports its type when available. It deliberately omits filesystem paths and exception details.

```json
{
  "success": true,
  "data": {
    "status": "healthy",
    "components": {
      "database": {"available": true},
      "historical_sales": {
        "available": true,
        "rows": 36550,
        "cutoff_date": "2025-12-31"
      },
      "model": {"available": true, "type": "RandomForestRegressor"},
      "metrics": {"available": true}
    }
  }
}
```

The example reflects the verified local demonstration artifacts. `GET /api/products` and `GET /api/stores` return arrays in `data`.

### Analytics and sales history

`GET /api/analytics` accepts optional query parameters:

- `start_date`, `end_date`: `YYYY-MM-DD`; start must not be after end.
- `product_id`, `store_id`, `category`: exact known identifiers/labels.

The response contains `summary`, `daily_sales`, `monthly_sales`, `revenue_by_product`, `revenue_by_store`, `revenue_by_category`, `promotion_comparison`, and available category filters. A valid filter with no matching rows returns a zero-valued summary and empty result arrays. Invalid dates or unknown filters return a JSON 4xx error.

```text
GET /api/analytics?product_id=P001&store_id=S001&start_date=2025-12-01
GET /api/analytics/export?product_id=P001&store_id=S001
GET /api/sales-history?product_id=P001&store_id=S001&start_date=2025-12-01
```

`/api/sales-history` requires both identifiers. Date filters are optional. The endpoint returns the pair, historical reference date, and `rows`.

### Forecast

`POST /api/forecast` accepts `product_id`, `store_id`, and `horizon` (exactly `7`, `14`, or `30`). Optional `future_promotions` is a JSON object keyed by date; if omitted, future promotions default to false. Unknown product-store pairs return `404`. The forecast always begins the day after the loaded historical cutoff; the included dataset's cutoff is 2025-12-31, so example dates start in January 2026 and are not live forecasts.

Request:

```json
{
  "product_id": "P001",
  "store_id": "S001",
  "horizon": 7
}
```

Abbreviated response excerpt from the saved model forecast for the same pair and cutoff:

```json
{
  "success": true,
  "data": {
    "product_id": "P001",
    "store_id": "S001",
    "horizon_days": 7,
    "historical_reference_date": "2025-12-31",
    "forecast_start_date": "2026-01-01",
    "summary": {
      "total_forecast_units": 135.781,
      "average_daily_forecast": 19.397
    },
    "forecast": [
      {"Date": "2026-01-01", "Forecast_Units": 19.9354927895, "Promotion": false}
    ]
  }
}
```

The full response also includes the forecast end date, min/max/total summary values, the historical sales context, and every forecast day. The output is recursively generated and predictions are clipped to non-negative values.

### Inventory

`GET /api/inventory` accepts optional `product_id`, `store_id`, free-text `q`, and `status` filters. Status values are `Out of Stock`, `Reorder Required`, `Healthy Stock`, `Overstock`, and `Not evaluated`. Uncomputed or stale recommendations are not presented as healthy.

`POST /api/inventory/update` requires `product_id` and `store_id`, plus one or more editable fields:

- `on_hand_stock` or its alias `current_stock` (not both), `on_order_stock`, `backorders`
- `lead_time_days`, `ordering_cost`, `annual_holding_cost_per_unit`
- `service_level` (`0.90`, `0.95`, or `0.99`), `demand_history_window_days`

All stock quantities must be non-negative whole numbers; lead time must be 1–365 whole days; costs must be finite and positive; the history window must be 2–3650 days. Changes persist in SQLite.

`POST /api/inventory/optimize` requires a known product-store pair. Its persisted inventory inputs and model forecasts are used; it does not accept replacement stock or cost values. `save_recommendation` defaults to `false`; set it to `true` to append the calculated decision to history. Optimization never changes on-hand, on-order, or backorder quantities.

```json
{
  "product_id": "P001",
  "store_id": "S001",
  "save_recommendation": false
}
```

The response includes the recommendation calculations, forecast dates, historical reference date, status, explanation, `saved`, and `recommendation_id` (`null` when not saved). `GET /api/inventory/recommendations` accepts optional `product_id`, `store_id`, and `limit` (1–1000).

The Inventory Management page uses a two-step bulk workflow. It starts a temporary batch, evaluates each inventory pair with `/api/inventory/optimize` using that `batch_id`, and updates its progress as each pair completes. Individual failures are reported without stopping later pairs. The app displays the calculated status summary before prompting the user.

Start a batch:

```json
{}
```

```json
{"success": true, "data": {"batch_id": "0123456789abcdef0123456789abcdef"}}
```

Each per-pair optimize request may include the returned `batch_id`; batch results cannot be individually saved. After the confirmation prompt, the page completes the batch with either `save_recommendations: true` or `false`:

```json
{"batch_id": "0123456789abcdef0123456789abcdef", "save_recommendations": true}
```

The completion response reports saved count, per-pair save failures, and `inventory_modified: false`. Batches expire after one hour or are consumed when completed; their calculations are held in memory and are not persistent until confirmed.

### Model performance and charts

`GET /api/model-performance` returns the actual persisted validation/test metrics, model metadata, historical reference date, and URLs for charts available under the configured reports directory. The chart route permits only the known five evaluation chart filenames; unknown or absent charts return a JSON 404.

### Error codes and status

| HTTP | Typical error code | Meaning |
|---|---|---|
| `400` | `invalid_request`, `forecast_error`, `forecast_or_inventory_error` | Malformed/missing fields, unsupported values, or invalid calculation input. |
| `404` | `product_not_found`, `store_not_found`, `product_store_not_found`, `chart_not_found`, `not_found` | Requested record or API resource does not exist. |
| `503` | `database_unavailable`, `sales_data_unavailable`, `model_unavailable`, `metrics_unavailable` | A required local data/model/database artifact is unavailable. |
| `500` | `internal_error` | Unexpected server-side error; details are logged server-side and omitted from the response. |

## Windows request examples

Run the app with `start.bat`, then use PowerShell:

```powershell
Invoke-RestMethod http://127.0.0.1:5000/api/health
Invoke-RestMethod 'http://127.0.0.1:5000/api/forecast' `
  -Method Post -ContentType 'application/json' `
  -Body '{"product_id":"P001","store_id":"S001","horizon":7}'
Invoke-RestMethod 'http://127.0.0.1:5000/api/inventory/optimize' `
  -Method Post -ContentType 'application/json' `
  -Body '{"product_id":"P001","store_id":"S001","save_recommendation":false}'
```

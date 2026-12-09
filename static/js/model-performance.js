(function () {
  "use strict";
  const R = window.RetailIQ;
  const errorBox = document.getElementById("performance-error");
  const metricNames = [
    ["MAE", "Mean absolute error", "Lower is better"],
    ["RMSE", "Root mean squared error", "Lower is better"],
    ["MAPE_percent", "MAPE", "Non-zero actual rows"],
    ["WAPE_percent", "WAPE", "Weighted absolute percentage"],
    ["R2", "R-squared", "Supplementary metric"]
  ];

  function metricValue(value, key) {
    if (value === null || value === undefined) return "N/A";
    if (key === "MAPE_percent" || key === "WAPE_percent") return R.number(value, 2) + "%";
    return R.number(value, 4);
  }

  function render(data) {
    R.clearError(errorBox);
    const metrics = data.metrics;
    const test = metrics.test.random_forest;
    document.getElementById("test-metric-cards").innerHTML = metricNames.map(function (item) {
      return "<article class='metric-card'><span>" + R.escapeHtml(item[1]) + "</span><strong>" + metricValue(test[item[0]], item[0]) + "</strong><small>" + R.escapeHtml(item[2]) + "</small></article>";
    }).join("");
    const metadata = data.model_metadata || {};
    document.getElementById("model-config-label").textContent = (metadata.n_estimators || "Saved") + " trees · depth " + (metadata.max_depth || "—");
    const rows = [];
    ["validation", "test"].forEach(function (split) {
      ["random_forest", "seasonal_naive"].forEach(function (model) {
        const values = metrics[split][model];
        rows.push("<tr><td>" + (split === "validation" ? "Validation" : "Test") + "</td><td>" + (model === "random_forest" ? "Random Forest" : "Seasonal naive") + "</td>"
          + "<td>" + metricValue(values.MAE, "MAE") + "</td><td>" + metricValue(values.RMSE, "RMSE") + "</td><td>" + metricValue(values.MAPE_percent, "MAPE_percent") + "</td><td>" + metricValue(values.WAPE_percent, "WAPE_percent") + "</td><td>" + metricValue(values.R2, "R2") + "</td></tr>");
      });
    });
    document.getElementById("metric-comparison-body").innerHTML = rows.join("");
    const charts = data.evaluation_charts || [];
    document.getElementById("evaluation-charts").innerHTML = charts.length ? charts.map(function (chart) {
      return "<article class='evaluation-chart'><h3>" + R.escapeHtml(chart.name) + "</h3><img src='" + R.escapeHtml(chart.url) + "' alt='" + R.escapeHtml(chart.name) + " chart' loading='lazy'></article>";
    }).join("") : "<div class='empty-state'>Saved evaluation charts are unavailable.</div>";
  }

  R.request("/api/model-performance").then(render).catch(function (error) {
    R.showError(errorBox, error);
    document.getElementById("test-metric-cards").innerHTML = "<div class='empty-state'>Measured metrics could not be loaded.</div>";
  });
})();

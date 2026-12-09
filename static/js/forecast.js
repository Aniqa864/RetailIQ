(function () {
  "use strict";
  const R = window.RetailIQ;
  const form = document.getElementById("forecast-form");
  const errorBox = document.getElementById("forecast-error");
  let latestForecast = null;
  let chart = null;

  function setSelect(select, options, valueKey, textFn) {
    select.innerHTML = options.map(function (row) {
      return "<option value='" + R.escapeHtml(row[valueKey]) + "'>" + R.escapeHtml(textFn(row)) + "</option>";
    }).join("");
  }

  function render(data) {
    latestForecast = data;
    document.getElementById("forecast-empty").hidden = true;
    document.getElementById("forecast-result").hidden = false;
    document.getElementById("forecast-total").textContent = R.number(data.summary.total_forecast_units, 1);
    document.getElementById("forecast-average").textContent = R.number(data.summary.average_daily_forecast, 2);
    document.getElementById("forecast-pair").textContent = data.product_id + " / " + data.store_id;
    document.getElementById("forecast-period").textContent = R.date(data.forecast_start_date) + " through " + R.date(data.forecast_end_date);
    document.getElementById("forecast-assumption").textContent = data.assumptions.promotion_schedule_supplied
      ? "Explicit future promotion schedule applied"
      : "No future promotions assumed";
    const history = data.historical_sales || [];
    const forecasts = data.forecast || [];
    const labels = history.map(function (row) { return row.Date; }).concat(forecasts.map(function (row) { return row.Date; }));
    const actualValues = history.map(function (row) { return row.Units_Sold; }).concat(forecasts.map(function () { return null; }));
    const predictedValues = history.map(function () { return null; }).concat(forecasts.map(function (row) { return row.Forecast_Units; }));
    if (chart) chart.destroy();
    if (window.Chart) {
      chart = new Chart(document.getElementById("forecast-chart"), {
        type: "line",
        data: { labels: labels.map(R.date), datasets: [
          { label: "Actual sales", data: actualValues, borderColor: "#829ab1", backgroundColor: "rgba(130,154,177,.08)", fill: false, pointRadius: 0, tension: .2 },
          { label: "Random Forest forecast", data: predictedValues, borderColor: "#087e8b", backgroundColor: "rgba(8,126,139,.08)", fill: false, pointRadius: 2, borderDash: [5, 4], tension: .2, spanGaps: false }
        ] },
        options: {
          responsive: true, maintainAspectRatio: false,
          interaction: { mode: "index", intersect: false },
          plugins: { legend: { position: "bottom", labels: { usePointStyle: true, boxWidth: 7, font: { size: 10 } } } },
          scales: { x: { grid: { display: false }, ticks: { maxTicksLimit: 10, maxRotation: 0, font: { size: 9 } } }, y: { beginAtZero: true, grid: { color: "#edf1f5" }, ticks: { font: { size: 9 } } } }
        }
      });
    }
    document.getElementById("forecast-table").innerHTML = forecasts.map(function (row) {
      return "<tr><td>" + R.date(row.Date) + "</td><td class='positive-value'>" + R.number(row.Forecast_Units, 2) + "</td><td>" + (row.Promotion ? "Yes" : "No") + "</td></tr>";
    }).join("");
    R.clearError(errorBox);
    R.refreshIcons();
  }

  Promise.all([R.request("/api/products"), R.request("/api/stores")])
    .then(function (results) {
      setSelect(document.getElementById("forecast-product"), results[0], "product_id", function (row) {
        return row.product_name + " (" + row.product_id + ")";
      });
      setSelect(document.getElementById("forecast-store"), results[1], "store_id", function (row) { return row.store_id; });
    })
    .catch(function (error) { R.showError(errorBox, error); });

  form.addEventListener("submit", async function (event) {
    event.preventDefault();
    const submit = document.getElementById("run-forecast");
    const loading = document.getElementById("forecast-loading");
    submit.disabled = true;
    loading.hidden = false;
    R.clearError(errorBox);
    try {
      const data = await R.request("/api/forecast", R.jsonRequest("POST", {
        product_id: document.getElementById("forecast-product").value,
        store_id: document.getElementById("forecast-store").value,
        horizon: Number(document.getElementById("forecast-horizon").value)
      }));
      render(data);
    } catch (error) {
      R.showError(errorBox, error);
    } finally {
      submit.disabled = false;
      loading.hidden = true;
    }
  });

  document.getElementById("export-forecast").addEventListener("click", function () {
    if (!latestForecast) {
      R.toast("Generate a forecast before exporting it.", "error");
      return;
    }
    R.downloadCsv(
      "retailiq_forecast_" + latestForecast.product_id + "_" + latestForecast.store_id + "_" + latestForecast.horizon_days + "_day.csv",
      latestForecast.forecast,
      ["Date", "Forecast_Units", "Promotion"]
    );
  });
})();

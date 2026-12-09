(function () {
  "use strict";
  const R = window.RetailIQ;
  const errorBox = document.getElementById("analytics-error");
  const charts = {};
  const palettes = ["#087e8b", "#49aaa7", "#829ab1", "#e0a14a", "#5470a5", "#9d7bb5", "#cf7183", "#5a9a77", "#567b8d", "#cfbd5b"];
  const queryControls = {
    start_date: "filter-start",
    end_date: "filter-end",
    product_id: "filter-product",
    store_id: "filter-store",
    category: "filter-category"
  };

  function filters() {
    const result = {};
    Object.keys(queryControls).forEach(function (key) {
      result[key] = document.getElementById(queryControls[key]).value;
    });
    return result;
  }

  function selectOptions(select, rows, valueKey, labelFn, firstLabel) {
    select.innerHTML = "<option value=''>" + R.escapeHtml(firstLabel) + "</option>" + rows.map(function (row) {
      return "<option value='" + R.escapeHtml(row[valueKey]) + "'>" + R.escapeHtml(labelFn(row)) + "</option>";
    }).join("");
  }

  function replaceChart(id, config) {
    if (charts[id]) charts[id].destroy();
    const canvas = document.getElementById(id);
    if (canvas && window.Chart) charts[id] = new Chart(canvas, config);
  }

  function commonOptions(horizontal) {
    const xScale = {
      type: horizontal ? "linear" : "category",
      grid: { color: "#edf1f5" },
      ticks: {
        font: { size: 9 },
        callback: horizontal ? function (value) { return R.shortNumber(value); } : undefined
      }
    };
    const yScale = {
      type: horizontal ? "category" : "linear",
      grid: horizontal ? { display: false } : { color: "#edf1f5" },
      ticks: { font: { size: 9 } }
    };
    if (horizontal) xScale.beginAtZero = true;
    else yScale.beginAtZero = true;
    return {
      responsive: true,
      maintainAspectRatio: false,
      indexAxis: horizontal ? "y" : "x",
      plugins: { legend: { display: false }, tooltip: { callbacks: { label: function (context) { return " " + R.number(context.raw, 2); } } } },
      scales: { x: xScale, y: yScale }
    };
  }

  function render(data) {
    R.clearError(errorBox);
    document.getElementById("analytics-loading").hidden = true;
    const summary = data.summary;
    document.getElementById("analytics-revenue").textContent = R.number(summary.total_revenue, 2);
    document.getElementById("analytics-units").textContent = R.number(summary.total_units_sold);
    document.getElementById("analytics-average-revenue").textContent = R.number(summary.average_daily_revenue, 2);
    document.getElementById("analytics-average-units").textContent = R.number(summary.average_daily_units, 1);
    document.getElementById("analytics-period").textContent = summary.start_date
      ? R.date(summary.start_date) + " – " + R.date(summary.end_date)
      : "No matching rows";
    const empty = document.getElementById("analytics-empty");
    empty.hidden = data.daily_sales.length > 0;

    replaceChart("analytics-trend", {
      type: "line",
      data: { labels: data.daily_sales.map(function (row) { return R.date(row.Date); }), datasets: [
        { label: "Units sold", data: data.daily_sales.map(function (row) { return row.Units_Sold; }), borderColor: "#087e8b", backgroundColor: "rgba(8,126,139,.10)", fill: true, tension: .25, yAxisID: "y", pointRadius: 0 },
        { label: "Revenue", data: data.daily_sales.map(function (row) { return row.Revenue; }), borderColor: "#e0a14a", tension: .25, yAxisID: "y1", pointRadius: 0 }
      ] },
      options: {
        responsive: true, maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: { legend: { position: "bottom", labels: { usePointStyle: true, boxWidth: 7, font: { size: 10 } } } },
        scales: {
          x: { grid: { display: false }, ticks: { maxTicksLimit: 10, maxRotation: 0, font: { size: 9 } } },
          y: { beginAtZero: true, grid: { color: "#edf1f5" }, ticks: { font: { size: 9 } } },
          y1: { beginAtZero: true, position: "right", grid: { display: false }, ticks: { font: { size: 9 }, callback: function (value) { return R.shortNumber(value); } } }
        }
      }
    });

    replaceChart("analytics-products", {
      type: "bar",
      data: { labels: data.revenue_by_product.map(function (row) { return row.Product_Name; }), datasets: [{ data: data.revenue_by_product.map(function (row) { return row.Revenue; }), backgroundColor: data.revenue_by_product.map(function (_, i) { return palettes[i % palettes.length]; }), borderRadius: 4 }] },
      options: commonOptions(true)
    });
    replaceChart("analytics-stores", {
      type: "bar",
      data: { labels: data.revenue_by_store.map(function (row) { return String(row.Store_ID); }), datasets: [{ data: data.revenue_by_store.map(function (row) { return row.Revenue; }), backgroundColor: "#49aaa7", borderRadius: 4 }] },
      options: commonOptions(false)
    });
    replaceChart("analytics-promotions", {
      type: "bar",
      data: { labels: data.promotion_comparison.map(function (row) { return row.Promotion === true ? "Promotion" : "No Promotion"; }), datasets: [{ data: data.promotion_comparison.map(function (row) { return row.Average_Units_Per_Product_Store_Day; }), backgroundColor: ["#829ab1", "#087e8b"], borderRadius: 4 }] },
      options: commonOptions(false)
    });
    const body = document.getElementById("analytics-category-body");
    body.innerHTML = data.revenue_by_category.length ? data.revenue_by_category.map(function (row) {
      return "<tr><td>" + R.escapeHtml(row.Category) + "</td><td>" + R.number(row.Units_Sold) + "</td><td class='align-right'>" + R.number(row.Revenue, 2) + "</td></tr>";
    }).join("") : "<tr><td colspan='3' class='muted-cell'>No matching categories.</td></tr>";
  }

  function loadAnalytics() {
    const button = document.getElementById("apply-analytics");
    button.disabled = true;
    document.getElementById("analytics-loading").hidden = false;
    R.request("/api/analytics" + R.queryString(filters()))
      .then(render)
      .catch(function (error) {
        document.getElementById("analytics-loading").hidden = true;
        R.showError(errorBox, error);
      })
      .finally(function () { button.disabled = false; });
  }

  Promise.all([
    R.request("/api/products"),
    R.request("/api/stores"),
    R.request("/api/analytics")
  ]).then(function (results) {
    selectOptions(document.getElementById("filter-product"), results[0], "product_id", function (row) { return row.product_name + " (" + row.product_id + ")"; }, "All products");
    selectOptions(document.getElementById("filter-store"), results[1], "store_id", function (row) { return row.store_id; }, "All stores");
    const categories = results[2].filters.categories || [];
    document.getElementById("filter-category").innerHTML = "<option value=''>All categories</option>" + categories.map(function (name) {
      return "<option value='" + R.escapeHtml(name) + "'>" + R.escapeHtml(name) + "</option>";
    }).join("");
    render(results[2]);
  }).catch(function (error) {
    document.getElementById("analytics-loading").hidden = true;
    R.showError(errorBox, error);
  });

  document.getElementById("apply-analytics").addEventListener("click", loadAnalytics);
  document.getElementById("reset-analytics").addEventListener("click", function () {
    Object.keys(queryControls).forEach(function (key) { document.getElementById(queryControls[key]).value = ""; });
    loadAnalytics();
  });
  document.getElementById("export-analytics").addEventListener("click", async function () {
    try {
      const response = await R.request("/api/analytics/export" + R.queryString(filters()), { headers: { Accept: "text/csv" } });
      const blob = await response.blob();
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = "retailiq_filtered_sales.csv";
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(link.href);
    } catch (error) {
      R.showError(errorBox, error);
    }
  });
})();

(function () {
  "use strict";
  const R = window.RetailIQ;
  const errorBox = document.getElementById("overview-error");
  const colors = ["#087e8b", "#49aaa7", "#829ab1", "#e0a14a", "#5470a5", "#9d7bb5", "#cf7183", "#5a9a77"];

  function noRows(canvasId, rows) {
    const canvas = document.getElementById(canvasId);
    if (!canvas) return;
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.textContent = "No data is available for this chart.";
    if (!rows || rows.length === 0) canvas.parentElement.replaceChild(empty, canvas);
  }

  function render(data) {
    R.clearError(errorBox);
    document.querySelectorAll("[data-loading-for]").forEach(function (element) {
      element.hidden = true;
    });
    document.getElementById("kpi-revenue").textContent = R.number(data.kpis.total_revenue, 2);
    document.getElementById("kpi-units").textContent = R.number(data.kpis.total_units_sold);
    document.getElementById("kpi-products").textContent = R.number(data.kpis.products);
    document.getElementById("kpi-stores").textContent = R.number(data.kpis.stores);
    const trend = data.monthly_sales || [];
    if (trend.length) {
      R.createChart(document.getElementById("overview-trend"), {
        type: "line",
        data: {
          labels: trend.map(function (row) { return R.date(row.Date); }),
          datasets: [
            { label: "Units sold", data: trend.map(function (row) { return row.Units_Sold; }), borderColor: "#087e8b", backgroundColor: "rgba(8,126,139,.10)", fill: true, tension: .3, yAxisID: "y", pointRadius: 2 },
            { label: "Revenue", data: trend.map(function (row) { return row.Revenue; }), borderColor: "#e0a14a", tension: .3, yAxisID: "y1", pointRadius: 2 }
          ]
        },
        options: {
          responsive: true, maintainAspectRatio: false,
          interaction: { mode: "index", intersect: false },
          plugins: { legend: { position: "bottom", labels: { usePointStyle: true, boxWidth: 7, font: { size: 10 } } } },
          scales: {
            x: { grid: { display: false }, ticks: { maxTicksLimit: 8, maxRotation: 0, font: { size: 9 } } },
            y: { beginAtZero: true, grid: { color: "#edf1f5" }, ticks: { font: { size: 9 } } },
            y1: { beginAtZero: true, position: "right", grid: { display: false }, ticks: { font: { size: 9 }, callback: function (value) { return R.shortNumber(value); } } }
          }
        }
      });
    } else noRows("overview-trend", trend);

    const counts = data.inventory.stock_status_counts || {};
    const statusLabels = ["Out of Stock", "Reorder Required", "Healthy Stock", "Overstock", "Not evaluated"];
    const statusColors = ["#b93e48", "#e08a5b", "#2a9a74", "#5470a5", "#cbd5e1"];
    R.createChart(document.getElementById("overview-inventory"), {
      type: "doughnut",
      data: { labels: statusLabels, datasets: [{ data: statusLabels.map(function (label) { return counts[label] || 0; }), backgroundColor: statusColors, borderWidth: 2, borderColor: "#fff" }] },
      options: { responsive: true, maintainAspectRatio: false, cutout: "62%", plugins: { legend: { position: "bottom", labels: { usePointStyle: true, boxWidth: 7, font: { size: 9 } } } } }
    });
    document.getElementById("inventory-evaluation-note").textContent =
      data.inventory.evaluated_pairs + " of " + data.inventory.total_pairs + " pairs have a current saved model recommendation; other pairs are shown as not evaluated.";

    const productsBody = document.getElementById("top-products-body");
    productsBody.innerHTML = data.top_products.length ? data.top_products.slice(0, 6).map(function (row) {
      return "<tr><td><strong>" + R.escapeHtml(row.Product_Name) + "</strong><br><span class='muted-cell'>" + R.escapeHtml(row.Product_ID) + "</span></td><td>" + R.number(row.Units_Sold) + "</td><td class='align-right'>" + R.number(row.Revenue, 2) + "</td></tr>";
    }).join("") : "<tr><td colspan='3' class='muted-cell'>No sales records.</td></tr>";

    const categories = data.revenue_by_category || [];
    if (categories.length) {
      R.createChart(document.getElementById("overview-categories"), {
        type: "doughnut",
        data: { labels: categories.map(function (row) { return row.Category; }), datasets: [{ data: categories.map(function (row) { return row.Revenue; }), backgroundColor: colors, borderColor: "#fff", borderWidth: 2 }] },
        options: { responsive: true, maintainAspectRatio: false, cutout: "58%", plugins: { legend: { position: "bottom", labels: { usePointStyle: true, boxWidth: 7, font: { size: 9 } } } } }
      });
    } else noRows("overview-categories", categories);

    const alerts = document.getElementById("stock-alerts");
    alerts.innerHTML = data.low_stock_alerts.length ? data.low_stock_alerts.slice(0, 6).map(function (row) {
      return "<article class='alert-item'><span class='alert-icon'><i data-lucide='triangle-alert'></i></span><span class='alert-copy'><strong>" + R.escapeHtml(row.product_name) + " · " + R.escapeHtml(row.store_id) + "</strong><small>On hand: " + R.number(row.on_hand_stock) + (row.reorder_point === null ? "" : " · Reorder at " + R.number(row.reorder_point, 1)) + "</small></span><span class='alert-status'>" + R.escapeHtml(row.stock_status) + "</span></article>";
    }).join("") : "<div class='empty-state'>No current low-stock alerts. Unoptimized records are not classified as healthy or at risk.</div>";
    R.refreshIcons();
  }

  R.request("/api/overview").then(render).catch(function (error) {
    R.showError(errorBox, error);
    document.querySelectorAll("[data-loading-for]").forEach(function (element) {
      element.hidden = true;
    });
    document.getElementById("top-products-body").innerHTML = "<tr><td colspan='3' class='muted-cell'>Historical sales could not be loaded.</td></tr>";
    document.getElementById("stock-alerts").textContent = "Inventory status could not be loaded.";
  });
})();

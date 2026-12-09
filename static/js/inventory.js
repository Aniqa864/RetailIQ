(function () {
  "use strict";
  const R = window.RetailIQ;
  const errorBox = document.getElementById("inventory-error");
  let allRows = [];
  let selectedRecommendation = null;

  function populateSelect(select, rows, valueKey, labelFn, firstLabel) {
    select.innerHTML = "<option value=''>" + R.escapeHtml(firstLabel) + "</option>" + rows.map(function (row) {
      return "<option value='" + R.escapeHtml(row[valueKey]) + "'>" + R.escapeHtml(labelFn(row)) + "</option>";
    }).join("");
  }

  function updateSummary(rows) {
    const counts = { "Out of Stock": 0, "Reorder Required": 0, "Healthy Stock": 0, Overstock: 0, "Not evaluated": 0 };
    rows.forEach(function (row) { counts[row.stock_status] = (counts[row.stock_status] || 0) + 1; });
    document.getElementById("inventory-pairs").textContent = R.number(rows.length);
    document.getElementById("inventory-units").textContent = R.number(rows.reduce(function (sum, row) { return sum + row.on_hand_stock; }, 0));
    document.getElementById("inventory-alert-count").textContent = R.number(counts["Out of Stock"] + counts["Reorder Required"]);
    document.getElementById("inventory-unevaluated").textContent = R.number(counts["Not evaluated"]);
  }

  function renderRows() {
    const product = document.getElementById("inventory-product-filter").value;
    const store = document.getElementById("inventory-store-filter").value;
    const status = document.getElementById("inventory-status-filter").value;
    const query = document.getElementById("inventory-search").value.trim().toLowerCase();
    const rows = allRows.filter(function (row) {
      return (!product || row.product_id === product)
        && (!store || row.store_id === store)
        && (!status || row.stock_status === status)
        && (!query || row.product_id.toLowerCase().includes(query) || row.product_name.toLowerCase().includes(query) || row.store_id.toLowerCase().includes(query));
    });
    updateSummary(rows);
    document.getElementById("inventory-table-note").textContent = "Showing " + rows.length + " of " + allRows.length + " product-store records. 'Not evaluated' means no recommendation matches the current persisted settings.";
    const body = document.getElementById("inventory-table-body");
    body.innerHTML = rows.length ? rows.map(function (row) {
      const index = allRows.indexOf(row);
      const reorder = row.reorder_point === null ? "—" : R.number(row.reorder_point, 1);
      const days = row.days_of_stock_remaining === null ? "—" : R.number(row.days_of_stock_remaining, 1);
      return "<tr><td><span class='product-cell'><strong>" + R.escapeHtml(row.product_name) + "</strong><small>" + R.escapeHtml(row.product_id) + " · " + R.escapeHtml(row.category) + "</small></span></td>"
        + "<td>" + R.escapeHtml(row.store_id) + "</td><td>" + R.number(row.on_hand_stock) + "</td><td>" + R.number(row.on_order_stock) + "</td><td>" + R.number(row.backorders) + "</td>"
        + "<td>" + R.number(row.lead_time_days) + " d</td><td>" + R.number(Number(row.service_level) * 100) + "%</td><td>" + reorder + "</td><td>" + days + "</td>"
        + "<td><span class='status-badge " + R.statusClass(row.stock_status) + "'>" + R.escapeHtml(row.stock_status) + "</span></td>"
        + "<td><span class='row-actions'><button type='button' class='action-button' data-edit-index='" + index + "'><i data-lucide='pencil'></i>Edit</button><button type='button' class='action-button' data-optimize-index='" + index + "'><i data-lucide='sparkles'></i>Optimize</button></span></td></tr>";
    }).join("") : "<tr><td colspan='11'><div class='empty-state'>No inventory records match the selected filters.</div></td></tr>";
    R.refreshIcons();
  }

  async function loadInventory() {
    R.clearError(errorBox);
    try {
      const result = await R.request("/api/inventory");
      allRows = result.inventory;
      renderRows();
    } catch (error) {
      R.showError(errorBox, error);
      document.getElementById("inventory-table-body").innerHTML = "<tr><td colspan='11' class='muted-cell'>Inventory could not be loaded.</td></tr>";
    }
  }

  async function loadHistory() {
    try {
      const history = await R.request("/api/inventory/recommendations?limit=30");
      const body = document.getElementById("recommendation-history-body");
      body.innerHTML = history.length ? history.map(function (row) {
        const recommendation = row.recommendation || {};
        return "<tr><td>" + R.timestamp(row.created_at) + "</td><td>" + R.escapeHtml(row.product_id) + " / " + R.escapeHtml(row.store_id) + "</td><td>" + R.date(row.historical_reference_date) + "</td>"
          + "<td><span class='status-badge " + R.statusClass(row.stock_status) + "'>" + R.escapeHtml(row.stock_status) + "</span></td><td>" + R.number(row.recommended_order_quantity) + "</td>"
          + "<td class='recommendation-copy'>" + R.escapeHtml(recommendation.recommendation_explanation || row.recommendation_explanation) + "</td></tr>";
      }).join("") : "<tr><td colspan='6'><div class='empty-state'>No replenishment recommendations have been saved yet.</div></td></tr>";
      R.refreshIcons();
    } catch (error) {
      document.getElementById("recommendation-history-body").innerHTML = "<tr><td colspan='6' class='muted-cell'>Recommendation history could not be loaded.</td></tr>";
    }
  }

  function renderBulkSummary(recommendations, failures, message) {
    const summary = document.getElementById("bulk-optimization-summary");
    const statusCounts = {
      "Out of Stock": 0,
      "Reorder Required": 0,
      "Healthy Stock": 0,
      Overstock: 0
    };
    recommendations.forEach(function (item) {
      statusCounts[item.stock_status] = (statusCounts[item.stock_status] || 0) + 1;
    });
    document.getElementById("bulk-optimization-summary-text").textContent = message;
    const counts = document.getElementById("bulk-optimization-status-counts");
    counts.innerHTML = "";
    Object.keys(statusCounts).forEach(function (status) {
      const item = document.createElement("li");
      item.textContent = status + ": " + statusCounts[status];
      counts.appendChild(item);
    });
    const failureList = document.getElementById("bulk-optimization-failures");
    failureList.innerHTML = "";
    failures.forEach(function (failure) {
      const item = document.createElement("li");
      item.textContent = failure.product_id + " / " + failure.store_id + ": " + failure.error;
      failureList.appendChild(item);
    });
    failureList.hidden = failures.length === 0;
    summary.hidden = false;
  }

  async function optimizeAllInventory() {
    const button = document.getElementById("optimize-all-inventory");
    const progress = document.getElementById("bulk-optimization-progress");
    const progressBar = document.getElementById("bulk-optimization-progress-bar");
    const progressText = document.getElementById("bulk-optimization-progress-text");
    const progressCount = document.getElementById("bulk-optimization-progress-count");
    const summary = document.getElementById("bulk-optimization-summary");
    const rows = allRows.slice();
    if (!rows.length) {
      R.showError(errorBox, new Error("Inventory records are not available to optimize."));
      return;
    }

    let batchId = null;
    let batchCompleted = false;
    const recommendations = [];
    const failures = [];
    button.disabled = true;
    progress.hidden = false;
    summary.hidden = true;
    progressBar.max = rows.length;
    progressBar.value = 0;
    progressCount.textContent = "0 / " + rows.length;
    R.clearError(errorBox);
    try {
      const batch = await R.request(
        "/api/inventory/optimization-batches",
        R.jsonRequest("POST", {})
      );
      batchId = batch.batch_id;
      for (let index = 0; index < rows.length; index += 1) {
        const row = rows[index];
        progressText.textContent = "Optimizing " + row.product_id + " / " + row.store_id;
        try {
          const response = await R.request(
            "/api/inventory/optimize",
            R.jsonRequest("POST", {
              product_id: row.product_id,
              store_id: row.store_id,
              batch_id: batchId,
              save_recommendation: false
            })
          );
          recommendations.push(response.recommendation);
        } catch (error) {
          failures.push({
            product_id: row.product_id,
            store_id: row.store_id,
            error: error.message
          });
        }
        progressBar.value = index + 1;
        progressCount.textContent = (index + 1) + " / " + rows.length;
      }

      renderBulkSummary(
        recommendations,
        failures,
        "Calculated " + recommendations.length + " of " + rows.length
          + " product-store combinations. No recommendations have been saved yet."
      );
      await new Promise(function (resolve) { window.requestAnimationFrame(resolve); });
      if (!recommendations.length) {
        await R.request(
          "/api/inventory/optimization-batches/complete",
          R.jsonRequest("POST", { batch_id: batchId, save_recommendations: false })
        );
        batchCompleted = true;
        document.getElementById("bulk-optimization-summary-text").textContent =
          "No recommendations were generated; nothing was saved.";
        return;
      }

      const confirmed = window.confirm(
        "Calculated " + recommendations.length + " recommendations. Save them to SQLite? "
          + "Failed combinations will be skipped. Stock quantities will not be changed."
      );
      const completion = await R.request(
        "/api/inventory/optimization-batches/complete",
        R.jsonRequest("POST", {
          batch_id: batchId,
          save_recommendations: confirmed
        })
      );
      batchCompleted = true;
      if (!confirmed) {
        document.getElementById("bulk-optimization-summary-text").textContent =
          "Recommendations were discarded; nothing was saved and stock quantities were not changed.";
        R.toast("Bulk recommendations were not saved.", "info");
        return;
      }

      completion.failures.forEach(function (failure) { failures.push(failure); });
      renderBulkSummary(
        recommendations,
        failures,
        "Saved " + completion.saved_count + " of " + recommendations.length
          + " calculated recommendations. Stock quantities were not changed; Overview data has been refreshed."
      );
      await Promise.all([
        loadInventory(),
        loadHistory(),
        R.request("/api/overview")
      ]);
      R.toast(
        completion.saved_count + " recommendations saved; inventory quantities were unchanged.",
        completion.saved_count ? "success" : "error"
      );
    } catch (error) {
      R.showError(errorBox, error);
      if (batchId && !batchCompleted) {
        try {
          await R.request(
            "/api/inventory/optimization-batches/complete",
            R.jsonRequest("POST", { batch_id: batchId, save_recommendations: false })
          );
        } catch (discardError) {
          R.showError(errorBox, new Error(error.message + " Batch cleanup also failed: " + discardError.message));
        }
      }
    } finally {
      button.disabled = false;
      progress.hidden = true;
    }
  }

  function openEdit(row) {
    document.getElementById("edit-product-id").value = row.product_id;
    document.getElementById("edit-store-id").value = row.store_id;
    document.getElementById("edit-modal-title").textContent = row.product_name + " · " + row.store_id;
    document.getElementById("edit-on-hand").value = row.on_hand_stock;
    document.getElementById("edit-on-order").value = row.on_order_stock;
    document.getElementById("edit-backorders").value = row.backorders;
    document.getElementById("edit-lead-time").value = row.lead_time_days;
    document.getElementById("edit-order-cost").value = row.ordering_cost;
    document.getElementById("edit-holding-cost").value = row.annual_holding_cost_per_unit;
    document.getElementById("edit-service-level").value = row.service_level;
    document.getElementById("edit-history-window").value = row.demand_history_window_days;
    document.getElementById("edit-modal").hidden = false;
  }

  function recommendationMarkup(result) {
    const fields = [
      ["Lead-time forecast", R.number(result.forecasted_demand_during_lead_time, 2) + " units"],
      ["Safety stock", R.number(result.safety_stock, 2) + " units"],
      ["Reorder point", R.number(result.reorder_point, 2) + " units"],
      ["EOQ", R.number(result.eoq, 2) + " units"],
      ["Inventory position", R.number(result.inventory_position) + " units"],
      ["Days of stock", result.days_of_stock_remaining === null ? "No positive forecast demand" : R.number(result.days_of_stock_remaining, 1) + " days"],
      ["Recommended order", R.number(result.recommended_order_quantity) + " units"],
      ["Stock status", result.stock_status]
    ];
    return "<div class='recommendation-metrics'>" + fields.map(function (field) {
      return "<div class='recommendation-metric'><span>" + R.escapeHtml(field[0]) + "</span><strong>" + R.escapeHtml(field[1]) + "</strong></div>";
    }).join("") + "</div><div class='recommendation-explanation'>" + R.escapeHtml(result.recommendation_explanation) + "</div>"
      + "<p class='recommendation-warning'>Forecast reference: " + R.date(result.historical_reference_date) + "; forecast starts " + R.date(result.forecast_start_date) + ". This is a historical-cutoff demonstration, not a live forecast. Saving stores the recommendation but does not place an order or modify stock.</p>";
  }

  async function optimizeRow(row, save) {
    const action = document.querySelector("[data-optimize-index='" + allRows.indexOf(row) + "']");
    if (action) action.disabled = true;
    R.clearError(errorBox);
    try {
      const response = await R.request("/api/inventory/optimize", R.jsonRequest("POST", {
        product_id: row.product_id,
        store_id: row.store_id,
        save_recommendation: Boolean(save)
      }));
      selectedRecommendation = { row: row, result: response.recommendation };
      if (save) {
        R.toast("Recommendation saved to SQLite history.", "success");
        document.getElementById("recommendation-modal").hidden = true;
        await Promise.all([loadInventory(), loadHistory()]);
      } else {
        document.getElementById("recommendation-result").innerHTML = recommendationMarkup(response.recommendation);
        document.getElementById("recommendation-modal").hidden = false;
        R.refreshIcons();
      }
    } catch (error) {
      R.showError(errorBox, error);
      R.toast(error.message, "error");
    } finally {
      if (action) action.disabled = false;
    }
  }

  Promise.all([R.request("/api/products"), R.request("/api/stores")])
    .then(function (results) {
      populateSelect(document.getElementById("inventory-product-filter"), results[0], "product_id", function (row) { return row.product_name + " (" + row.product_id + ")"; }, "All products");
      populateSelect(document.getElementById("inventory-store-filter"), results[1], "store_id", function (row) { return row.store_id; }, "All stores");
    })
    .catch(function (error) { R.showError(errorBox, error); });

  document.getElementById("inventory-table-body").addEventListener("click", function (event) {
    const edit = event.target.closest("[data-edit-index]");
    const optimize = event.target.closest("[data-optimize-index]");
    if (edit) openEdit(allRows[Number(edit.dataset.editIndex)]);
    if (optimize) optimizeRow(allRows[Number(optimize.dataset.optimizeIndex)], false);
  });
  ["inventory-search", "inventory-product-filter", "inventory-store-filter", "inventory-status-filter"].forEach(function (id) {
    document.getElementById(id).addEventListener(id === "inventory-search" ? "input" : "change", renderRows);
  });
  document.getElementById("refresh-inventory").addEventListener("click", loadInventory);
  document.getElementById("refresh-recommendations").addEventListener("click", loadHistory);
  document.getElementById("optimize-all-inventory").addEventListener("click", optimizeAllInventory);

  document.getElementById("edit-inventory-form").addEventListener("submit", async function (event) {
    event.preventDefault();
    const button = document.getElementById("save-inventory");
    button.disabled = true;
    const payload = {
      product_id: document.getElementById("edit-product-id").value,
      store_id: document.getElementById("edit-store-id").value,
      on_hand_stock: Number(document.getElementById("edit-on-hand").value),
      on_order_stock: Number(document.getElementById("edit-on-order").value),
      backorders: Number(document.getElementById("edit-backorders").value),
      lead_time_days: Number(document.getElementById("edit-lead-time").value),
      ordering_cost: Number(document.getElementById("edit-order-cost").value),
      annual_holding_cost_per_unit: Number(document.getElementById("edit-holding-cost").value),
      service_level: Number(document.getElementById("edit-service-level").value),
      demand_history_window_days: Number(document.getElementById("edit-history-window").value)
    };
    try {
      await R.request("/api/inventory/update", R.jsonRequest("POST", payload));
      document.getElementById("edit-modal").hidden = true;
      R.toast("Inventory settings saved.", "success");
      await loadInventory();
    } catch (error) {
      R.showError(errorBox, error);
      R.toast(error.message, "error");
    } finally {
      button.disabled = false;
    }
  });
  document.getElementById("save-recommendation").addEventListener("click", function () {
    if (selectedRecommendation) optimizeRow(selectedRecommendation.row, true);
  });

  loadInventory();
  loadHistory();
})();

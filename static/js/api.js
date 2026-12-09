(function () {
  "use strict";

  function escapeHtml(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (char) {
      return {
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
      }[char];
    });
  }

  async function request(url, options) {
    const response = await fetch(url, Object.assign({
      headers: { Accept: "application/json" }
    }, options || {}));
    const contentType = response.headers.get("content-type") || "";
    if (!contentType.includes("application/json")) {
      if (!response.ok) throw new Error("The server returned an unexpected response.");
      return response;
    }
    const payload = await response.json();
    if (!response.ok || !payload.success) {
      const message = payload && payload.error && payload.error.message
        ? payload.error.message
        : "The request could not be completed.";
      throw new Error(message);
    }
    return payload.data;
  }

  function jsonRequest(method, body) {
    return {
      method: method,
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(body)
    };
  }

  function number(value, digits) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
    return new Intl.NumberFormat(undefined, {
      maximumFractionDigits: digits === undefined ? 0 : digits,
      minimumFractionDigits: digits === undefined ? 0 : digits
    }).format(Number(value));
  }

  function shortNumber(value) {
    const numberValue = Number(value);
    if (!Number.isFinite(numberValue)) return "—";
    return new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 }).format(numberValue);
  }

  function date(value) {
    if (!value) return "—";
    const parsed = new Date(value + "T00:00:00");
    return Number.isNaN(parsed.getTime()) ? String(value) : parsed.toLocaleDateString(undefined, {
      year: "numeric", month: "short", day: "numeric"
    });
  }

  function timestamp(value) {
    if (!value) return "—";
    const parsed = new Date(value.replace(" ", "T") + (value.endsWith("Z") ? "" : "Z"));
    return Number.isNaN(parsed.getTime()) ? String(value) : parsed.toLocaleString();
  }

  function statusClass(status) {
    return "status-" + String(status || "not-evaluated").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/(^-|-$)/g, "");
  }

  function showError(element, error) {
    if (!element) return;
    element.textContent = error && error.message ? error.message : String(error);
    element.hidden = false;
  }

  function clearError(element) {
    if (element) {
      element.textContent = "";
      element.hidden = true;
    }
  }

  function toast(message, kind) {
    const region = document.getElementById("toast-region");
    if (!region) return;
    const item = document.createElement("div");
    item.className = "toast " + (kind || "");
    item.textContent = message;
    region.appendChild(item);
    window.setTimeout(function () { item.remove(); }, 4200);
  }

  function createChart(canvas, config) {
    if (!canvas || !window.Chart) return null;
    const previous = Chart.getChart(canvas);
    if (previous) previous.destroy();
    return new Chart(canvas, config);
  }

  function downloadCsv(filename, rows, columns) {
    const escapeCell = function (value) {
      const text = value === null || value === undefined ? "" : String(value);
      return '"' + text.replace(/"/g, '""') + '"';
    };
    const lines = [columns.map(escapeCell).join(",")];
    rows.forEach(function (row) {
      lines.push(columns.map(function (column) { return escapeCell(row[column]); }).join(","));
    });
    const blob = new Blob(["\ufeff" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(link.href);
  }

  function queryString(values) {
    const params = new URLSearchParams();
    Object.keys(values || {}).forEach(function (key) {
      if (values[key] !== undefined && values[key] !== null && values[key] !== "") {
        params.set(key, values[key]);
      }
    });
    const result = params.toString();
    return result ? "?" + result : "";
  }

  function refreshIcons() {
    if (window.lucide && typeof window.lucide.createIcons === "function") {
      window.lucide.createIcons();
    }
  }

  window.RetailIQ = {
    request: request,
    jsonRequest: jsonRequest,
    escapeHtml: escapeHtml,
    number: number,
    shortNumber: shortNumber,
    date: date,
    timestamp: timestamp,
    statusClass: statusClass,
    showError: showError,
    clearError: clearError,
    toast: toast,
    createChart: createChart,
    downloadCsv: downloadCsv,
    queryString: queryString,
    refreshIcons: refreshIcons
  };
})();

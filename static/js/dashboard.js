(function () {
  "use strict";
  const R = window.RetailIQ;
  if (!R) return;

  R.request("/api/health")
    .then(function (health) {
      const label = document.getElementById("health-label");
      const dot = document.querySelector(".status-dot");
      if (label) label.textContent = health.status === "healthy" ? "System ready" : "System needs attention";
      if (dot) dot.classList.add(health.status === "healthy" ? "online" : "offline");
      const sales = health.components && health.components.historical_sales;
      if (sales && sales.cutoff_date) {
        document.querySelectorAll("[data-cutoff-date]").forEach(function (element) {
          element.textContent = R.date(sales.cutoff_date);
        });
      }
    })
    .catch(function () {
      const label = document.getElementById("health-label");
      const dot = document.querySelector(".status-dot");
      if (label) label.textContent = "System unavailable";
      if (dot) dot.classList.add("offline");
    });

  const sidebar = document.getElementById("sidebar");
  const scrim = document.getElementById("sidebar-scrim");
  const toggle = document.getElementById("menu-toggle");
  function closeMenu() {
    if (sidebar) sidebar.classList.remove("open");
    if (scrim) scrim.classList.remove("open");
  }
  if (toggle) {
    toggle.addEventListener("click", function () {
      if (sidebar) sidebar.classList.toggle("open");
      if (scrim) scrim.classList.toggle("open");
    });
  }
  if (scrim) scrim.addEventListener("click", closeMenu);
  document.querySelectorAll(".main-nav .nav-link, .sidebar-bottom .nav-link").forEach(function (link) {
    link.addEventListener("click", closeMenu);
  });
  document.querySelectorAll("[data-close-modal]").forEach(function (button) {
    button.addEventListener("click", function () {
      const modal = document.getElementById(button.dataset.closeModal);
      if (modal) modal.hidden = true;
    });
  });
  R.refreshIcons();
})();

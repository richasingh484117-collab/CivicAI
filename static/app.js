(function () {
  // Mobile menu
  var nav = document.querySelector(".nav");
  var toggle = document.querySelector(".nav-toggle");
  if (nav && toggle) {
    toggle.addEventListener("click", function () { nav.classList.toggle("open"); });
  }

  // User dropdown
  var menu = document.querySelector(".user-menu");
  if (menu) {
    var btn = menu.querySelector(".user-btn");
    btn.addEventListener("click", function (e) {
      e.stopPropagation();
      menu.classList.toggle("open");
    });
    document.addEventListener("click", function () { menu.classList.remove("open"); });
  }

  // Toasts (auto-hide after 5 seconds)
  document.querySelectorAll(".toast").forEach(function (toast) {
    function close() {
      toast.classList.add("hide");
      setTimeout(function () { toast.remove(); }, 300);
    }
    var x = toast.querySelector(".toast-x");
    if (x) x.addEventListener("click", close);
    setTimeout(close, 5000);
  });

  // Count-up numbers
  document.querySelectorAll("[data-count]").forEach(function (el) {
    var end = parseInt(el.getAttribute("data-count"), 10) || 0;
    if (end === 0) return;
    var start = null, duration = 900;
    el.textContent = "0";
    function step(ts) {
      if (!start) start = ts;
      var p = Math.min((ts - start) / duration, 1);
      el.textContent = Math.round(end * (1 - Math.pow(1 - p, 3)));
      if (p < 1) requestAnimationFrame(step); else el.textContent = end;
    }
    requestAnimationFrame(step);
  });
})();
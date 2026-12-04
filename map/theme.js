/* Shared light/dark/auto theme toggle for both pages. Persists the viewer's
   explicit choice (not auto-detected) in localStorage; dispatches a
   "themechange" event on <html> so each page can re-render anything that
   reads CSS color variables into JS (chart fills, map marker colors). */
(function () {
  "use strict";

  var themeBtn = document.getElementById("theme-toggle");
  if (!themeBtn) return;
  var osDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)");

  function effectiveIsDark() {
    var t = document.documentElement.getAttribute("data-theme");
    if (t === "dark") return true;
    if (t === "light") return false;
    return !!(osDark && osDark.matches);
  }
  function applyThemeLabel() {
    var t = document.documentElement.getAttribute("data-theme");
    themeBtn.textContent = t === "dark" ? "🌑 Oscuro" : t === "light" ? "☀️ Claro" : "🌓 Auto";
  }
  function notify() {
    document.documentElement.dispatchEvent(new CustomEvent("themechange"));
  }

  try {
    var saved = localStorage.getItem("theme");
    if (saved) document.documentElement.setAttribute("data-theme", saved);
  } catch (e) {}
  applyThemeLabel();

  themeBtn.addEventListener("click", function () {
    var cur = document.documentElement.getAttribute("data-theme");
    var next;
    if (cur === "dark") next = "light";
    else if (cur === "light") next = null; // -> auto
    else next = effectiveIsDark() ? "light" : "dark"; // auto -> always flips the look
    if (next) document.documentElement.setAttribute("data-theme", next);
    else document.documentElement.removeAttribute("data-theme");
    try {
      if (next) localStorage.setItem("theme", next);
      else localStorage.removeItem("theme");
    } catch (e) {}
    applyThemeLabel();
    notify();
  });
  if (osDark && osDark.addEventListener) {
    osDark.addEventListener("change", function () {
      if (!document.documentElement.getAttribute("data-theme")) notify();
    });
  }
})();

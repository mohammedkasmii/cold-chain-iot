/* Light/dark theme switch shared by every page. Emits "coldchain:themechange" so charts can repaint. */
(() => {
  "use strict";

  const button = document.getElementById("theme-toggle");
  const darkQuery = window.matchMedia("(prefers-color-scheme: dark)");
  const MOON = "M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z";
  const SUN = "M12 4V2m0 20v-2m8-8h2M2 12h2m13.7-5.7 1.4-1.4M4.9 19.1l1.4-1.4m0-11.4L4.9 4.9m14.2 14.2-1.4-1.4M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z";

  function effectiveTheme() {
    return document.documentElement.dataset.theme || (darkQuery.matches ? "dark" : "light");
  }

  function sync() {
    const dark = effectiveTheme() === "dark";
    button.setAttribute("aria-label", dark ? "Passer en thème clair" : "Passer en thème sombre");
    button.querySelector("path").setAttribute("d", dark ? SUN : MOON);
    document.dispatchEvent(new CustomEvent("coldchain:themechange"));
  }

  button.addEventListener("click", () => {
    const next = effectiveTheme() === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("coldchain-theme", next); } catch (e) { /* private mode */ }
    sync();
  });
  darkQuery.addEventListener("change", sync);
  sync();
})();

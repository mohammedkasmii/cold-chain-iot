/* Chaîne du froid — live dashboard.
   Polls /dashboard-data/ and renders the status hero, charts, alert episodes and table. */
(() => {
  "use strict";

  const config = JSON.parse(document.getElementById("config").textContent);
  const REFRESH_MS = { "1h": 10000, "24h": 10000, "7d": 60000 };
  const THERMO = { top: 26, bottom: 258, span: 40, below: 25 }; // scale = threshold-25 … threshold+15

  const $ = (id) => document.getElementById(id);
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

  const num1 = new Intl.NumberFormat("fr-FR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const int = new Intl.NumberFormat("fr-FR");
  const timeFmt = new Intl.DateTimeFormat("fr-FR", { hour: "2-digit", minute: "2-digit" });
  const timeSecFmt = new Intl.DateTimeFormat("fr-FR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  const dayTimeFmt = new Intl.DateTimeFormat("fr-FR", { weekday: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });

  let period = loadPref("coldchain-period", "24h");
  let data = null;
  let clockOffset = 0; // server time - browser time, so "il y a X s" is right even if clocks differ
  let refreshTimer = null;
  let requestId = 0;
  let serverReachable = true;

  /* ---------- small helpers ---------- */

  function loadPref(key, fallback) {
    try { return localStorage.getItem(key) || fallback; } catch (e) { return fallback; }
  }
  function savePref(key, value) {
    try { localStorage.setItem(key, value); } catch (e) { /* private mode: keep in memory only */ }
  }

  function nowServer() { return Date.now() + clockOffset; }

  function ageSeconds(isoDate) { return Math.max(0, (nowServer() - Date.parse(isoDate)) / 1000); }

  function ago(seconds) {
    if (seconds < 60) return `il y a ${Math.round(seconds)} s`;
    if (seconds < 3600) return `il y a ${Math.floor(seconds / 60)} min`;
    if (seconds < 86400) return `il y a ${Math.floor(seconds / 3600)} h`;
    return `il y a ${Math.floor(seconds / 86400)} j`;
  }

  function duration(seconds) {
    if (seconds < 60) return "moins d'une minute";
    if (seconds < 3600) return `${Math.round(seconds / 60)} min`;
    const h = Math.floor(seconds / 3600);
    const m = Math.round((seconds % 3600) / 60);
    return m ? `${h} h ${String(m).padStart(2, "0")}` : `${h} h`;
  }

  function isToday(date) {
    const d = new Date(date);
    const t = new Date(nowServer());
    return d.toDateString() === t.toDateString();
  }

  function formatWhen(iso) { return isToday(iso) ? timeFmt.format(new Date(iso)) : dayTimeFmt.format(new Date(iso)); }

  function sensorOnline() {
    return Boolean(data && data.latest && ageSeconds(data.latest.date) <= data.offline_after);
  }

  /* ---------- status hero ---------- */

  const STATES = {
    empty: { icon: "icon-wait", chip: "En attente" },
    offline: { icon: "icon-offline", chip: "Hors ligne" },
    ok: { icon: "icon-ok", chip: "Conforme" },
    warning: { icon: "icon-warning", chip: "Attention" },
    alert: { icon: "icon-alert", chip: "Alerte" },
  };

  function computeState() {
    if (!data || !data.latest) return "empty";
    if (!sensorOnline()) return "offline";
    const t = data.latest.temperature;
    if (t > data.threshold) return "alert";
    if (t > data.threshold - data.warning_margin) return "warning";
    return "ok";
  }

  function renderStatus() {
    const state = computeState();
    const hero = $("hero");
    hero.dataset.state = state;
    $("status-icon").setAttribute("href", `#${STATES[state].icon}`);
    $("status-chip-text").textContent = STATES[state].chip;

    let title;
    let detail;
    if (state === "empty") {
      title = "Aucune mesure pour l'instant";
      detail = "Branchez l'ESP8266 : les mesures apparaîtront ici toutes les 10 secondes.";
    } else {
      const t = data.latest.temperature;
      const seuil = `${num1.format(data.threshold)} °C`;
      if (state === "offline") {
        title = "Capteur hors ligne";
        detail = `Dernière mesure ${ago(ageSeconds(data.latest.date))}. Vérifiez l'alimentation et le Wi-Fi de l'ESP8266.`;
      } else if (state === "alert") {
        const ongoing = data.episodes.find((e) => e.ongoing);
        title = ongoing ? `Seuil dépassé depuis ${duration(ageSeconds(ongoing.start))}` : "Seuil dépassé";
        detail = `${num1.format(t)} °C pour un seuil de ${seuil}.`;
        if (ongoing && ongoing.peak > t) detail += ` Pic à ${num1.format(ongoing.peak)} °C.`;
      } else if (state === "warning") {
        title = "Proche du seuil";
        detail = `${num1.format(t)} °C, à ${num1.format(data.threshold - t)} °C du seuil de ${seuil}.`;
      } else {
        title = "Température conforme";
        detail = `${num1.format(t)} °C, soit ${num1.format(data.threshold - t)} °C sous le seuil de ${seuil}.`;
      }
    }
    $("status-title").textContent = title;
    $("status-detail").textContent = detail;

    $("reading-temp").textContent = data && data.latest ? num1.format(data.latest.temperature) : "–";
    $("reading-hum").textContent = data && data.latest ? num1.format(data.latest.humidity) : "–";
    $("reading-threshold").textContent = data ? num1.format(data.threshold) : "–";
    renderThermometer();
  }

  /* ---------- thermometer ---------- */

  function thermoY(temperature) {
    const min = data.threshold - THERMO.below;
    const ratio = Math.min(1, Math.max(0, (temperature - min) / THERMO.span));
    return THERMO.bottom - ratio * (THERMO.bottom - THERMO.top);
  }

  let scaleBuiltFor = null;

  function renderThermometer() {
    if (!data) return;
    if (scaleBuiltFor !== data.threshold) {
      const min = data.threshold - THERMO.below;
      const ns = "http://www.w3.org/2000/svg";
      const scale = $("thermo-scale");
      scale.replaceChildren();
      for (let t = Math.ceil(min / 10) * 10; t <= min + THERMO.span; t += 10) {
        const y = thermoY(t);
        const line = document.createElementNS(ns, "line");
        line.setAttribute("x1", "23"); line.setAttribute("x2", "29");
        line.setAttribute("y1", y); line.setAttribute("y2", y);
        const text = document.createElementNS(ns, "text");
        text.setAttribute("x", "20"); text.setAttribute("y", y + 4);
        text.setAttribute("text-anchor", "end");
        text.textContent = `${t}°`;
        scale.append(line, text);
      }
      const ty = thermoY(data.threshold);
      $("thermo-threshold").querySelectorAll("line").forEach((l) => { l.setAttribute("y1", ty); l.setAttribute("y2", ty); });
      $("thermo-threshold").querySelector("text").setAttribute("y", ty);
      scaleBuiltFor = data.threshold;
    }
    const fill = $("thermo-fill");
    const y = data.latest ? thermoY(data.latest.temperature) : THERMO.bottom + 20;
    fill.setAttribute("y", y);
    fill.setAttribute("height", 330 - y);
  }

  /* ---------- sensor badge ---------- */

  function renderSensor() {
    const badge = $("sensor");
    if (!serverReachable) {
      badge.dataset.state = "offline";
      $("sensor-label").textContent = "Serveur injoignable";
      $("sensor-age").textContent = data && data.latest ? `dernière mesure ${ago(ageSeconds(data.latest.date))}` : "";
      return;
    }
    if (!data || !data.latest) {
      badge.dataset.state = "unknown";
      $("sensor-label").textContent = data ? "Aucune mesure reçue" : "Connexion au serveur…";
      $("sensor-age").textContent = "";
      return;
    }
    const online = sensorOnline();
    badge.dataset.state = online ? "online" : "offline";
    $("sensor-label").textContent = online ? "Capteur en ligne" : "Capteur hors ligne";
    $("sensor-age").textContent = `dernière mesure ${ago(ageSeconds(data.latest.date))}`;
  }

  /* ---------- charts ---------- */

  const crosshair = {
    id: "crosshair",
    afterDatasetsDraw(chart) {
      const active = chart.tooltip && chart.tooltip.getActiveElements();
      if (!active || !active.length) return;
      const { ctx, chartArea } = chart;
      const x = active[0].element.x;
      ctx.save();
      ctx.strokeStyle = css("--axis");
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x, chartArea.top);
      ctx.lineTo(x, chartArea.bottom);
      ctx.stroke();
      ctx.restore();
    },
  };

  const thresholdLine = {
    id: "thresholdLine",
    afterDatasetsDraw(chart, args, opts) {
      if (opts.value == null) return;
      const { ctx, chartArea, scales } = chart;
      const y = scales.y.getPixelForValue(opts.value);
      if (y < chartArea.top || y > chartArea.bottom) return;
      ctx.save();
      ctx.strokeStyle = css("--critical");
      ctx.lineWidth = 1.5;
      ctx.setLineDash([5, 4]);
      ctx.beginPath();
      ctx.moveTo(chartArea.left, y);
      ctx.lineTo(chartArea.right, y);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = css("--critical-ink");
      ctx.font = `600 12px ${css("--font")}`;
      ctx.textAlign = "right";
      ctx.fillText(`Seuil ${num1.format(opts.value)} °C`, chartArea.right, y - 6);
      ctx.restore();
    },
  };

  // One chart per measure (never a dual-axis chart); $colorVar is the CSS token for its line.
  const charts = {};

  function createCharts() {
    charts.temp = new Chart($("chart-temp"), chartConfig("°C"));
    charts.hum = new Chart($("chart-hum"), chartConfig("%"));
    charts.temp.$colorVar = "--series-temp";
    charts.hum.$colorVar = "--series-hum";
    applyChartTheme();
  }

  function chartConfig(unit) {
    return {
      type: "line",
      data: { datasets: [{ data: [], parsing: false, borderWidth: 2, pointRadius: 0, pointHoverRadius: 5, pointHoverBorderWidth: 2, tension: 0.25 }] },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        layout: { padding: { top: 18 } },
        scales: {
          x: {
            type: "time",
            time: {
              tooltipFormat: "dd/MM/yyyy HH:mm",
              displayFormats: { second: "HH:mm:ss", minute: "HH:mm", hour: "HH:mm", day: "dd/MM" },
            },
            grid: { display: false },
            ticks: { maxRotation: 0, autoSkipPadding: 28 },
          },
          y: {
            grace: "8%",
            border: { display: false },
            ticks: { maxTicksLimit: 5, callback: (v) => num1.format(v) },
          },
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            displayColors: false,
            padding: 10,
            borderWidth: 1,
            callbacks: { label: (ctx) => `${num1.format(ctx.parsed.y)} ${unit}` },
          },
          thresholdLine: { value: null },
        },
      },
      plugins: [crosshair, thresholdLine],
    };
  }

  function applyChartTheme() {
    const font = { family: css("--font"), size: 12 };
    for (const chart of Object.values(charts)) {
      const color = css(chart.$colorVar);
      const ds = chart.data.datasets[0];
      ds.borderColor = color;
      ds.pointHoverBackgroundColor = color;
      ds.pointHoverBorderColor = css("--surface");
      const { x, y } = chart.options.scales;
      x.ticks.color = y.ticks.color = css("--muted");
      x.ticks.font = y.ticks.font = font;
      x.border = { color: css("--axis") };
      y.grid = { color: css("--hair") };
      Object.assign(chart.options.plugins.tooltip, {
        backgroundColor: css("--surface"),
        borderColor: css("--hair"),
        titleColor: css("--ink"),
        bodyColor: css("--ink"),
        titleFont: { ...font, weight: "500" },
        bodyFont: { ...font, size: 14, weight: "600" },
      });
      chart.update("none");
    }
  }

  function renderCharts() {
    const series = data.series;
    const spanMs = { "1h": 3600e3, "24h": 86400e3, "7d": 7 * 86400e3 }[data.period];
    // Break the line where the sensor was off instead of drawing a straight line across the gap.
    const gapMs = Math.max(60e3, 3 * (spanMs / 240));
    const points = (key) => {
      const out = [];
      series.forEach((p, i) => {
        const x = Date.parse(p.date);
        if (i > 0 && x - Date.parse(series[i - 1].date) > gapMs) out.push({ x: x - 1, y: null });
        out.push({ x, y: p[key] });
      });
      return out;
    };
    charts.temp.data.datasets[0].data = points("temperature");
    charts.hum.data.datasets[0].data = points("humidity");

    // Keep the threshold visible on the temperature chart even when readings are far from it.
    const temps = series.map((p) => p.temperature);
    const y = charts.temp.options.scales.y;
    y.suggestedMin = Math.min(data.threshold, ...temps) - 1;
    y.suggestedMax = Math.max(data.threshold, ...temps) + 1;
    charts.temp.options.plugins.thresholdLine.value = data.threshold;

    const now = nowServer();
    for (const chart of [charts.temp, charts.hum]) {
      chart.options.scales.x.min = now - spanMs;
      chart.options.scales.x.max = now;
      chart.update("none");
      chart.canvas.parentElement.querySelector(".chart-empty").hidden = series.length > 0;
    }
  }

  /* ---------- period stats, episodes, table ---------- */

  function renderStats() {
    for (const dd of document.querySelectorAll("[data-stat]")) {
      const value = data.stats[dd.dataset.stat];
      if (value == null) { dd.textContent = "–"; continue; }
      dd.textContent = dd.dataset.unit ? `${num1.format(value)} ${dd.dataset.unit}` : int.format(value);
    }
  }

  function renderEpisodes() {
    const list = $("episodes");
    list.replaceChildren();
    for (const e of data.episodes) {
      const li = document.createElement("li");
      const end = e.ongoing ? nowServer() : Date.parse(e.end);
      const seconds = (end - Date.parse(e.start)) / 1000;
      const when = e.ongoing ? `Depuis ${formatWhen(e.start)}` : `De ${formatWhen(e.start)} à ${timeFmt.format(new Date(e.end))}`;
      li.innerHTML = `
        <svg class="episode-icon" viewBox="0 0 24 24" aria-hidden="true"><use href="#icon-alert" /></svg>
        <span class="episode-when"></span>
        <span class="episode-meta"></span>`;
      li.querySelector(".episode-when").textContent = when;
      if (e.ongoing) {
        const live = document.createElement("span");
        live.className = "episode-live";
        live.textContent = "En cours";
        li.querySelector(".episode-when").append(live);
      }
      li.querySelector(".episode-meta").textContent =
        `${duration(seconds)}, pic à ${num1.format(e.peak)} °C, ${int.format(e.count)} mesure${e.count > 1 ? "s" : ""}`;
      list.append(li);
    }
    $("episodes-empty").hidden = data.episodes.length > 0;
  }

  function renderTable() {
    const body = $("recent-rows");
    body.replaceChildren();
    for (const m of data.recent) {
      const tr = document.createElement("tr");
      const when = isToday(m.date) ? timeSecFmt.format(new Date(m.date)) : formatWhen(m.date);
      const over = m.temperature > data.threshold;
      tr.innerHTML = "<td></td><td></td><td></td>";
      tr.cells[0].textContent = when;
      if (over) {
        tr.cells[1].className = "over";
        tr.cells[1].innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><use href="#icon-alert" /></svg>';
        tr.cells[1].title = "Au-dessus du seuil";
      }
      tr.cells[1].append(`${num1.format(m.temperature)} °C`);
      tr.cells[2].textContent = `${num1.format(m.humidity)} %`;
      body.append(tr);
    }
    $("recent-empty").hidden = data.recent.length > 0;
    body.closest("table").hidden = data.recent.length === 0;
  }

  /* ---------- data loading ---------- */

  async function refresh() {
    clearTimeout(refreshTimer);
    const id = ++requestId;
    try {
      const response = await fetch(`${config.dataUrl}?period=${period}`, { cache: "no-store" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const payload = await response.json();
      if (id !== requestId) return; // a newer request (period change) already won
      clockOffset = Date.parse(payload.server_time) - Date.now();
      data = payload;
      serverReachable = true;
      $("banner").hidden = true;
      renderStatus();
      renderSensor();
      renderStats();
      renderCharts();
      renderEpisodes();
      renderTable();
    } catch (error) {
      if (id !== requestId) return;
      serverReachable = false;
      $("banner").textContent =
        "Serveur Django injoignable. Vérifiez qu'il tourne (python manage.py runserver 0.0.0.0:8000) ; nouvel essai automatique.";
      $("banner").hidden = false;
      renderSensor();
    } finally {
      if (id === requestId && !document.hidden) refreshTimer = setTimeout(refresh, REFRESH_MS[period]);
    }
  }

  /* ---------- controls ---------- */

  function setPeriod(next) {
    period = next;
    savePref("coldchain-period", next);
    for (const button of $("periods").querySelectorAll("button")) {
      const checked = button.dataset.period === next;
      button.setAttribute("aria-checked", String(checked));
      button.tabIndex = checked ? 0 : -1;
    }
    $("export-link").href = `${config.exportUrl}?period=${next}`;
    refresh();
  }

  $("periods").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-period]");
    if (button) setPeriod(button.dataset.period);
  });

  $("periods").addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    const buttons = [...$("periods").querySelectorAll("button")];
    const index = buttons.findIndex((b) => b.dataset.period === period);
    const next = buttons[(index + (event.key === "ArrowRight" ? 1 : buttons.length - 1)) % buttons.length];
    setPeriod(next.dataset.period);
    next.focus();
  });

  const darkQuery = window.matchMedia("(prefers-color-scheme: dark)");
  const MOON = "M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z";
  const SUN = "M12 4V2m0 20v-2m8-8h2M2 12h2m13.7-5.7 1.4-1.4M4.9 19.1l1.4-1.4m0-11.4L4.9 4.9m14.2 14.2-1.4-1.4M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z";

  function effectiveTheme() {
    return document.documentElement.dataset.theme || (darkQuery.matches ? "dark" : "light");
  }

  function syncThemeButton() {
    const dark = effectiveTheme() === "dark";
    $("theme-toggle").setAttribute("aria-label", dark ? "Passer en thème clair" : "Passer en thème sombre");
    $("theme-toggle").querySelector("path").setAttribute("d", dark ? SUN : MOON);
  }

  $("theme-toggle").addEventListener("click", () => {
    const next = effectiveTheme() === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    savePref("coldchain-theme", next);
    syncThemeButton();
    applyChartTheme();
  });
  darkQuery.addEventListener("change", () => { syncThemeButton(); applyChartTheme(); });

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) clearTimeout(refreshTimer);
    else refresh();
  });

  // Tick every second so "il y a X s" and the online/offline state stay current between polls.
  setInterval(() => {
    if (!data) return;
    renderSensor();
    const state = computeState();
    if (state !== $("hero").dataset.state || state === "alert" || state === "offline") renderStatus();
  }, 1000);

  if ("serviceWorker" in navigator && window.isSecureContext) {
    navigator.serviceWorker.register(config.swUrl).catch(() => { /* dashboard works without it */ });
  }

  createCharts();
  syncThemeButton();
  setPeriod(["1h", "24h", "7d"].includes(period) ? period : "24h");
})();

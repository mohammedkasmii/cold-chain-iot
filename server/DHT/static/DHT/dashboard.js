/* Chaîne du froid — live dashboard.
   Polls /dashboard-data/ and renders the status hero, charts, alert episodes and table. */
(() => {
  "use strict";

  const { num1, create: createChart, applyTheme, points } = window.ColdCharts;
  const config = JSON.parse(document.getElementById("config").textContent);
  const REFRESH_MS = { "1h": 10000, "24h": 10000, "7d": 60000 };
  const SPAN_MS = { "1h": 3600e3, "24h": 86400e3, "7d": 7 * 86400e3 };
  const THERMO = { top: 26, bottom: 258, min: -10, span: 40 }; // scale = -10 … 30 °C

  const $ = (id) => document.getElementById(id);
  const int = new Intl.NumberFormat("fr-FR");
  const num2 = new Intl.NumberFormat("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const signed1 = new Intl.NumberFormat("fr-FR", { minimumFractionDigits: 1, maximumFractionDigits: 1, signDisplay: "exceptZero" });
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
    return new Date(date).toDateString() === new Date(nowServer()).toDateString();
  }

  function formatWhen(iso) { return isToday(iso) ? timeFmt.format(new Date(iso)) : dayTimeFmt.format(new Date(iso)); }

  function sensorOnline() {
    return Boolean(data && data.latest && ageSeconds(data.latest.date) <= data.offline_after);
  }

  function forecastMinutes() {
    const p = data && data.prediction;
    return p && p.eta_minutes != null ? p.eta_minutes : null;
  }

  /** Distance in °C to the nearest limit of the normal range. */
  function limitGap() {
    const { min, max } = data.normal_range;
    return Math.min(data.latest.temperature - min, max - data.latest.temperature);
  }

  function showNote(id, text) {
    const note = $(id);
    note.hidden = !text;
    if (text) note.querySelector("span").textContent = text;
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
    // The server decides compliance (DHT/compliance.py); never recompute it here.
    if (data.latest.compliance !== "normal") return "alert";
    const eta = forecastMinutes();
    if (limitGap() < data.warning_margin || (eta !== null && eta <= data.prediction_minutes)) return "warning";
    return "ok";
  }

  function renderStatus() {
    const state = computeState();
    $("hero").dataset.state = state;
    $("status-icon").setAttribute("href", `#${STATES[state].icon}`);
    $("status-chip-text").textContent = STATES[state].chip;

    let title;
    let detail;
    const eta = forecastMinutes();
    if (state === "empty") {
      title = "Aucune mesure pour l'instant";
      detail = "Branchez l'ESP8266 : les mesures apparaîtront ici toutes les 10 secondes.";
    } else {
      const t = data.latest.temperature;
      const { min, max } = data.normal_range;
      const range = `${num1.format(min)} à ${num1.format(max)} °C`;
      if (state === "offline") {
        title = "Capteur hors ligne";
        const was = data.latest.compliance === "normal" ? "conforme" : "hors plage";
        detail = `État actuel inconnu. Dernière mesure ${ago(ageSeconds(data.latest.date))} : ${num1.format(t)} °C (${was}). Vérifiez l'alimentation et le Wi-Fi de l'ESP8266.`;
      } else if (state === "alert") {
        const ongoing = data.episodes.find((e) => e.ongoing);
        const what = data.latest.compliance === "low" ? "Température trop basse" : "Température trop haute";
        title = ongoing ? `${what}, hors plage depuis ${duration(ageSeconds(ongoing.start))}` : what;
        detail = `${num1.format(t)} °C pour une plage normale de ${range}.`;
        if (ongoing && ongoing.max > ongoing.min) {
          detail += ` Depuis le début : ${num1.format(ongoing.min)} à ${num1.format(ongoing.max)} °C.`;
        }
      } else if (eta !== null && eta <= data.prediction_minutes) {
        title = `Limite atteinte dans ~${eta} min`;
        detail = `${num1.format(t)} °C et en hausse : la limite de ${num1.format(max)} °C sera dépassée si rien ne change.`;
      } else if (state === "warning") {
        title = "Conforme, proche d'une limite";
        detail = `${num1.format(t)} °C, à ${num1.format(limitGap())} °C de la limite. Plage normale : ${range}.`;
      } else {
        title = "Température conforme";
        detail = `${num1.format(t)} °C, dans la plage normale de ${range}.`;
      }
    }
    $("status-title").textContent = title;
    $("status-detail").textContent = detail;

    // A forecast beyond the alert window is still useful context, shown as a quiet note.
    const farForecast = state !== "alert" && eta !== null && eta > data.prediction_minutes;
    showNote("status-forecast", farForecast
      ? `À ce rythme (${signed1.format(data.prediction.slope_per_hour)} °C/h), limite de ${num1.format(data.normal_range.max)} °C atteinte dans ~${eta} min.`
      : "");
    showNote("status-silence", data && data.silenced_until
      ? `Alertes en pause jusqu'à ${formatWhen(data.silenced_until)} (commande /silence sur Telegram).`
      : "");

    const latest = data && data.latest;
    $("reading-temp").textContent = latest ? num1.format(latest.temperature) : "–";
    $("reading-hum").textContent = latest ? num1.format(latest.humidity) : "–";
    $("reading-dew").textContent = latest && latest.dew_point != null ? num1.format(latest.dew_point) : "–";
    $("reading-range").textContent = data ? `${int.format(data.normal_range.min)} à ${int.format(data.normal_range.max)}` : "–";
    const slope = data && data.prediction ? data.prediction.slope_per_hour : null;
    $("reading-trend").textContent = slope !== null && latest ? `${signed1.format(slope)} °C/h` : "";
    renderThermometer();
  }

  /* ---------- AI forecast (DHT/forecast.py): a hint, never an incident ---------- */

  const NO_FORECAST = {
    history: "il faut au moins 15 minutes de mesures.",
    gap: "des mesures manquent dans les 15 dernières minutes.",
    offline: "le capteur est hors ligne.",
    domain: "les mesures sortent des valeurs connues du modèle (données de réfrigérateur).",
    model: "le modèle ne répond pas.",
  };

  function renderForecast() {
    const f = data.forecast;
    // The page may be older than the sensor's silence: do not keep showing an old forecast.
    const reason = f.state === "ok" && !sensorOnline() ? "offline" : f.reason;
    const risk = f.risk && !reason;
    $("forecast").dataset.state = reason ? "unavailable" : risk ? "risk" : "ok";
    $("forecast-badge").hidden = !risk;
    $("forecast-title").textContent = reason ? "Prévision IA indisponible" : `Prévision IA : ${num2.format(f.temperature)} °C dans ${f.minutes} min`;
    if (reason) $("forecast-text").textContent = `Pas de prévision : ${NO_FORECAST[reason]}`;
    else if (risk) $("forecast-text").textContent = `Conforme maintenant, mais ${f.side === "high" ? "au-dessus de" : "en dessous de"} ` +
      `${int.format(f.side === "high" ? data.normal_range.max : data.normal_range.min)} °C dans ${f.minutes} min` +
      `${f.borderline ? " (cas limite : l'écart est inférieur à 0,01 °C)" : ""}. Vérifiez la porte et le réfrigérateur.`;
    else if (data.latest.compliance !== "normal") $("forecast-text").textContent = "La température est déjà hors plage : suivez l'incident.";
    else $("forecast-text").textContent = "Aucune sortie de plage prévue.";
  }

  /* ---------- incident stored in the database ---------- */

  function renderIncident() {
    const incident = data.incident;
    $("incident").dataset.state = incident ? "open" : "none";
    $("incident-title").textContent = incident ? `Incident ${incident.id} en cours` : "Pas d'incident";
    $("incident-text").textContent = incident
      ? `Depuis ${formatWhen(incident.start)}, de ${num1.format(incident.min)} à ${num1.format(incident.max)} °C, ` +
        `compteur d'alertes : ${int.format(incident.count)}.`
      : "Aucun incident ouvert.";
    // Operators appear as the counter grows: above 0, 3 and 6 (decided by the server).
    $("incident-operators").replaceChildren(...(incident ? incident.operators : [])
      .filter((o) => o.solicited || o.ack)
      .map((o) => {
        const li = document.createElement("li");
        li.dataset.ack = o.ack;
        li.textContent = `${o.label} : ${o.ack ? "acquitté" : "à acquitter"}`;
        return li;
      }));
    $("incident-offline").hidden = !incident || sensorOnline();
  }

  /* ---------- thermometer ---------- */

  function thermoY(temperature) {
    const ratio = Math.min(1, Math.max(0, (temperature - THERMO.min) / THERMO.span));
    return THERMO.bottom - ratio * (THERMO.bottom - THERMO.top);
  }

  let scaleBuilt = false;

  function renderThermometer() {
    if (!data) return;
    if (!scaleBuilt) {
      const ns = "http://www.w3.org/2000/svg";
      const scale = $("thermo-scale");
      scale.replaceChildren();
      for (let t = THERMO.min; t <= THERMO.min + THERMO.span; t += 10) {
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
      for (const limit of ["min", "max"]) {
        const ty = thermoY(data.normal_range[limit]);
        const line = $("thermo-threshold").querySelector(`line[data-limit="${limit}"]`);
        line.setAttribute("y1", ty);
        line.setAttribute("y2", ty);
        $("thermo-threshold").querySelector(`text[data-limit="${limit}"]`).setAttribute("y", ty);
      }
      scaleBuilt = true;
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

  const charts = {
    temp: createChart($("chart-temp"), { colorVar: "--series-temp", unit: "°C" }),
    hum: createChart($("chart-hum"), { colorVar: "--series-hum", unit: "%" }),
  };

  function renderCharts() {
    const series = data.series;
    const spanMs = SPAN_MS[data.period];
    // Break the line where the sensor was off instead of drawing a straight line across the gap.
    const gapMs = Math.max(60e3, 3 * (spanMs / 240));
    charts.temp.data.datasets[0].data = points(series, "temperature", gapMs);
    charts.hum.data.datasets[0].data = points(series, "humidity", gapMs);

    // Keep the normal range visible on the temperature chart even when readings are far from it.
    const temps = series.map((p) => p.temperature);
    const y = charts.temp.options.scales.y;
    const { min, max } = data.normal_range;
    y.suggestedMin = Math.min(min, ...temps) - 1;
    y.suggestedMax = Math.max(max, ...temps) + 1;
    charts.temp.options.plugins.refLines.band = { min, max };
    charts.temp.options.plugins.refLines.lines = [
      { value: max, label: `Max ${num1.format(max)} °C` },
      { value: min, label: `Min ${num1.format(min)} °C` },
    ];

    const now = nowServer();
    for (const chart of Object.values(charts)) {
      chart.options.scales.x.min = now - spanMs;
      chart.options.scales.x.max = now;
      chart.update("none");
      chart.canvas.parentElement.querySelector(".chart-empty").hidden = series.length > 0;
    }
  }

  document.addEventListener("coldchain:themechange", () => Object.values(charts).forEach(applyTheme));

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
        `${duration(seconds)}, de ${num1.format(e.min)} à ${num1.format(e.max)} °C, ${int.format(e.count)} mesure${e.count > 1 ? "s" : ""}`;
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
      tr.innerHTML = "<td></td><td></td><td></td>";
      tr.cells[0].textContent = when;
      if (m.compliance !== "normal") {
        tr.cells[1].className = "over";
        tr.cells[1].innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><use href="#icon-alert" /></svg>';
        tr.cells[1].title = "Hors de la plage normale";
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
      if (response.status === 403) { // session ended
        location.assign(`${config.loginUrl}?next=${encodeURIComponent(location.pathname)}`);
        return;
      }
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const payload = await response.json();
      if (id !== requestId) return; // a newer request (period change) already won
      clockOffset = Date.parse(payload.server_time) - Date.now();
      data = payload;
      serverReachable = true;
      $("banner").hidden = true;
      renderStatus();
      renderIncident();
      renderForecast();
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

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) clearTimeout(refreshTimer);
    else refresh();
  });

  // Tick every second so "il y a X s" and the online/offline state stay current between polls.
  setInterval(() => {
    if (!data) return;
    renderSensor();
    renderIncident();
    renderForecast();
    const state = computeState();
    if (state !== $("hero").dataset.state || state === "alert" || state === "offline") renderStatus();
  }, 1000);

  if ("serviceWorker" in navigator && window.isSecureContext) {
    navigator.serviceWorker.register(config.swUrl).catch(() => { /* dashboard works without it */ });
  }

  setPeriod(["1h", "24h", "7d"].includes(period) ? period : "24h");
})();

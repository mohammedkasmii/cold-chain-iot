/* Batch traceability page: temperature chart with the allowed range as a band. */
(() => {
  "use strict";

  const { num1, create, applyTheme, points } = window.ColdCharts;
  const data = JSON.parse(document.getElementById("batch-chart").textContent);
  const { ongoing } = JSON.parse(document.getElementById("batch-config").textContent);

  const chart = create(document.getElementById("chart-batch"), { colorVar: "--series-temp", unit: "°C" });
  chart.data.datasets[0].data = points(data.series, "temperature", 60e3);

  const temps = data.series.map((p) => p.temperature);
  chart.options.scales.y.suggestedMin = Math.min(data.min, ...temps) - 1;
  chart.options.scales.y.suggestedMax = Math.max(data.max, ...temps) + 1;
  chart.options.plugins.refLines = {
    band: { min: data.min, max: data.max },
    lines: [
      { value: data.max, label: `Max ${num1.format(data.max)} °C` },
      { value: data.min, label: `Min ${num1.format(data.min)} °C` },
    ],
  };
  chart.update("none");

  document.addEventListener("coldchain:themechange", () => applyTheme(chart));

  // An ongoing batch keeps receiving readings: refresh the page every minute while visible.
  if (ongoing) {
    setInterval(() => { if (!document.hidden) location.reload(); }, 60000);
  }
})();

/* Shared Chart.js setup: one measure per chart (never dual-axis), crosshair tooltip,
   dashed reference lines (threshold, batch range) and an optional "allowed range" band. */
window.ColdCharts = (() => {
  "use strict";

  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const num1 = new Intl.NumberFormat("fr-FR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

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

  // options.plugins.refLines = { band: {min, max} | null, lines: [{value, label}] }
  const refLines = {
    id: "refLines",
    beforeDatasetsDraw(chart, args, opts) {
      if (!opts.band) return;
      const { ctx, chartArea, scales } = chart;
      const top = Math.max(chartArea.top, scales.y.getPixelForValue(opts.band.max));
      const bottom = Math.min(chartArea.bottom, scales.y.getPixelForValue(opts.band.min));
      if (bottom <= top) return;
      ctx.save();
      ctx.fillStyle = css("--band");
      ctx.fillRect(chartArea.left, top, chartArea.right - chartArea.left, bottom - top);
      ctx.restore();
    },
    afterDatasetsDraw(chart, args, opts) {
      const { ctx, chartArea, scales } = chart;
      for (const line of opts.lines || []) {
        const y = scales.y.getPixelForValue(line.value);
        if (y < chartArea.top || y > chartArea.bottom) continue;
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
        ctx.fillText(line.label, chartArea.right, y - 6);
        ctx.restore();
      }
    },
  };

  function create(canvas, { colorVar, unit }) {
    const chart = new Chart(canvas, {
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
          refLines: { band: null, lines: [] },
        },
      },
      plugins: [crosshair, refLines],
    });
    chart.$colorVar = colorVar;
    applyTheme(chart);
    return chart;
  }

  function applyTheme(chart) {
    const font = { family: css("--font"), size: 12 };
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

  /** Points for Chart.js, with a null inserted wherever readings are missing (line break). */
  function points(series, key, gapMs) {
    const out = [];
    series.forEach((p, i) => {
      const x = Date.parse(p.date);
      if (i > 0 && x - Date.parse(series[i - 1].date) > gapMs) out.push({ x: x - 1, y: null });
      out.push({ x, y: p[key] });
    });
    return out;
  }

  return { css, num1, create, applyTheme, points };
})();

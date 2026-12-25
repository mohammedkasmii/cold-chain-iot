"""PNG chart of temperature and humidity (two stacked panels, never a dual axis) for Telegram."""

import io
from datetime import datetime

import matplotlib

matplotlib.use("Agg")  # no display: render to memory only

import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from django.utils import timezone  # noqa: E402

from .compliance import MAX_OK, MIN_OK  # noqa: E402
from .dashboard import downsample, measures_since  # noqa: E402

INK, MUTED, HAIR = "#0e2235", "#6f8293", "#d6e0e8"
TEMP_COLOR, HUM_COLOR, CRITICAL = "#2a78d6", "#1baf7a", "#d03b3b"
PERIOD_LABELS = {"1h": "1 heure", "24h": "24 heures", "7d": "7 jours"}


def render_chart_png(period):
    """Return PNG bytes, or None when there is no data for the period."""
    rows = list(measures_since(period).order_by("date").values_list("date", "temperature", "humidity"))
    if not rows:
        return None
    series = downsample(rows, period)
    tz = timezone.get_current_timezone()
    dates = [datetime.fromisoformat(p["date"]).astimezone(tz) for p in series]

    fig, (ax_t, ax_h) = plt.subplots(2, 1, figsize=(8, 5.2), sharex=True, dpi=150,
                                     gridspec_kw={"height_ratios": [3, 2]})
    fig.patch.set_facecolor("white")

    ax_t.plot(dates, [p["temperature"] for p in series], color=TEMP_COLOR, linewidth=2)
    for label, limit in (("Min", MIN_OK), ("Max", MAX_OK)):
        ax_t.axhline(limit, color=CRITICAL, linewidth=1.2, linestyle=(0, (5, 4)))
        ax_t.annotate(f"{label} {limit:.1f} °C".replace(".", ","), xy=(1, limit), xycoords=("axes fraction", "data"),
                      xytext=(0, 4), textcoords="offset points", ha="right", color=CRITICAL, fontsize=9,
                      fontweight="bold")
    ax_t.set_title(f"Température (°C), {PERIOD_LABELS[period]}", loc="left", color=INK, fontsize=11)

    ax_h.plot(dates, [p["humidity"] for p in series], color=HUM_COLOR, linewidth=2)
    ax_h.set_title("Humidité (%)", loc="left", color=INK, fontsize=11)

    for ax in (ax_t, ax_h):
        ax.grid(axis="y", color=HAIR, linewidth=0.8)
        ax.tick_params(colors=MUTED, labelsize=9)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(HAIR)
    ax_h.xaxis.set_major_formatter(mdates.DateFormatter("%d/%m" if period == "7d" else "%H:%M", tz=tz))

    fig.tight_layout()
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png")
    plt.close(fig)
    return buffer.getvalue()

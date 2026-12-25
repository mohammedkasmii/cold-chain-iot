"""Batch traceability: compliance report and QR code for a product batch."""

from datetime import datetime

import qrcode
import qrcode.image.svg
from django.conf import settings

from .compliance import is_compliant
from .metrics import episodes, mean_kinetic_temperature, time_out_of_range_seconds

VERDICT_STATES = {"waiting": "empty", "ok": "ok", "ok_ongoing": "ok", "broken": "alert"}
VERDICT_LABELS = {
    "waiting": "En attente de mesures",
    "ok": "Chaîne du froid respectée",
    "ok_ongoing": "Conforme jusqu'ici",
    "broken": "Chaîne du froid rompue",
}


def batch_report(batch):
    rows = list(batch.measures().values_list("date", "temperature", "humidity"))

    def is_out(t):
        # Each product has its own range (2-8 °C by default), stated on its page.
        return not is_compliant(t, batch.min_temperature, batch.max_temperature)

    temperatures = [t for _, t, _ in rows]
    excursions = episodes(rows, is_out)
    out_seconds = time_out_of_range_seconds(rows, is_out)

    if not rows:
        verdict = "waiting"
    elif excursions:
        verdict = "broken"
    else:
        verdict = "ok_ongoing" if batch.is_ongoing else "ok"

    for excursion in excursions:
        excursion["start_dt"] = datetime.fromisoformat(excursion["start"])
        excursion["end_dt"] = datetime.fromisoformat(excursion["end"])
        excursion["extreme"] = excursion["max"] if excursion["max"] > batch.max_temperature else excursion["min"]
        excursion["side"] = "au-dessus" if excursion["max"] > batch.max_temperature else "en dessous"

    return {
        "verdict": verdict,
        "verdict_label": VERDICT_LABELS[verdict],
        "state": VERDICT_STATES[verdict],
        "out_label": human_duration(out_seconds),
        "count": len(rows),
        "min": min(temperatures) if rows else None,
        "max": max(temperatures) if rows else None,
        "avg": round(sum(temperatures) / len(rows), 1) if rows else None,
        "mkt": mean_kinetic_temperature(temperatures),
        "out_seconds": out_seconds,
        "out_percent": round(100 * sum(map(is_out, temperatures)) / len(rows), 1) if rows else 0,
        "excursions": excursions,
        "series": [{"date": d.isoformat(), "temperature": t} for d, t, _ in rows],
    }


def human_duration(seconds):
    if seconds == 0:
        return "0 min"
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 3600:
        return f"{round(seconds / 60)} min"
    hours, rest = divmod(seconds, 3600)
    return f"{hours} h {rest // 60:02d}"


def batch_public_url(request, batch):
    """Absolute URL put in the QR code; PUBLIC_BASE_URL wins so phones never get 127.0.0.1."""
    path = batch.get_absolute_url()
    if settings.PUBLIC_BASE_URL:
        return settings.PUBLIC_BASE_URL + path
    return request.build_absolute_uri(path)


def qr_svg(data):
    image = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    return image.to_string(encoding="unicode")

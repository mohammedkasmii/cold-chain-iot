"""Telegram bot commands as plain functions returning text, so they are easy to test.

The polling loop lives in management/commands/telegram_bot.py.
"""

import re
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .batches import batch_report
from .compliance import MAX_OK, MIN_OK, is_compliant
from .dashboard import PERIODS, latest_prediction
from .metrics import dew_point
from .models import AlertSettings, Batch, Dht11

MAX_SILENCE = timedelta(hours=24)

HELP = (
    "Commandes disponibles :\n"
    "/temp : mesure actuelle et tendance\n"
    "/graphe [1h|24h|7d] : courbe de température et d'humidité\n"
    "/seuil [valeur] : voir ou changer le seuil de notification (ex. /seuil 28)\n"
    "/silence [30m|2h|off] : mettre les alertes en pause\n"
    "/lots : état des lots suivis"
)


def fmt(value):
    return f"{value:.1f}".replace(".", ",")


def normal_range():
    return f"{fmt(MIN_OK)} à {fmt(MAX_OK)} °C"


def local_time(dt):
    return timezone.localtime(dt).strftime("%H:%M")


def cmd_temp():
    latest = Dht11.objects.order_by("-date").first()
    if latest is None:
        return "Aucune mesure reçue pour l'instant. Vérifiez que l'ESP8266 est branché."
    config = AlertSettings.load()
    age = (timezone.now() - latest.date).total_seconds()
    lines = [
        f"Température : {fmt(latest.temperature)} °C",
        f"Humidité : {fmt(latest.humidity)} %",
    ]
    dew = dew_point(latest.temperature, latest.humidity)
    if dew is not None:
        lines.append(f"Point de rosée : {fmt(dew)} °C")

    if age > settings.SENSOR_OFFLINE_AFTER_SECONDS:
        state = "conforme" if is_compliant(latest.temperature) else "hors plage"
        lines.append(f"⚪ Capteur hors ligne : état actuel inconnu (dernière mesure {state})")
    elif is_compliant(latest.temperature):
        lines.append(f"🟢 Conforme (plage normale : {normal_range()})")
    else:
        lines.append(f"🔴 Hors plage (plage normale : {normal_range()})")

    prediction = latest_prediction(latest)
    if prediction:
        trend = f"Tendance : {prediction['slope_per_hour']:+.1f} °C/h".replace(".", ",")
        if prediction["eta_minutes"] is not None:
            trend += f", limite de {fmt(MAX_OK)} °C atteinte dans ~{prediction['eta_minutes']} min"
        lines.append(trend)

    lines.append(f"Mesure de {local_time(latest.date)}")
    if config.is_silenced:
        lines.append(f"🔕 Alertes en pause jusqu'à {local_time(config.silenced_until)}")
    return "\n".join(lines)


def cmd_seuil(argument):
    config = AlertSettings.load()
    if not argument:
        inactive = "" if settings.NOTIFICATION_MODE == "demo25" else " (inactif : NOTIFICATION_MODE n'est pas demo25)"
        return f"Seuil de notification : {fmt(config.threshold)} °C{inactive}. Pour le changer : /seuil 28"
    try:
        value = float(argument.replace(",", "."))
    except ValueError:
        return "Valeur invalide. Exemple : /seuil 28 ou /seuil 27,5"
    if not -40 <= value <= 80:
        return "Le seuil doit être entre -40 et 80 °C."
    config.threshold = value
    config.save(update_fields=["threshold", "updated"])
    return (
        f"✅ Nouveau seuil de notification : {fmt(value)} °C. "
        f"La plage normale reste {normal_range()}."
    )


def parse_duration(text):
    """'30m', '2h', '1h30', '45' (minutes) -> timedelta, or None if invalid."""
    match = re.fullmatch(r"\s*(?:(\d+)\s*h)?\s*(\d+)?\s*(?:m|min)?\s*", text.lower())
    if not match or not any(match.groups()):
        return None
    hours, minutes = int(match.group(1) or 0), int(match.group(2) or 0)
    return timedelta(hours=hours, minutes=minutes)


def cmd_silence(argument):
    config = AlertSettings.load()
    if not argument:
        if config.is_silenced:
            return f"🔕 Alertes en pause jusqu'à {local_time(config.silenced_until)}. /silence off pour les réactiver."
        return "Les alertes sont actives. Exemple : /silence 30m ou /silence 2h"
    if argument.strip().lower() in {"off", "stop", "non", "0"}:
        config.silenced_until = None
        config.save(update_fields=["silenced_until", "updated"])
        return "🔔 Alertes réactivées."
    duration = parse_duration(argument)
    if duration is None or duration <= timedelta(0):
        return "Durée invalide. Exemples : /silence 30m, /silence 2h, /silence 1h30"
    duration = min(duration, MAX_SILENCE)
    config.silenced_until = timezone.now() + duration
    config.save(update_fields=["silenced_until", "updated"])
    return f"🔕 Alertes en pause jusqu'à {local_time(config.silenced_until)}."


def cmd_lots(base_url=""):
    batches = list(Batch.objects.all()[:10])
    if not batches:
        return "Aucun lot suivi. Créez-en un depuis le tableau de bord, page Lots."
    icons = {"ok": "🟢", "alert": "🔴", "empty": "⚪"}
    lines = []
    for batch in batches:
        report = batch_report(batch)
        line = f"{icons[report['state']]} {batch.name} : {report['verdict_label']}"
        if base_url:
            line += f"\n{base_url}{batch.get_absolute_url()}"
        lines.append(line)
    return "\n".join(lines)


def parse_period(argument):
    value = (argument or "24h").strip().lower().replace("j", "d")
    return value if value in PERIODS else None

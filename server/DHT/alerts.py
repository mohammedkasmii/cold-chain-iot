"""Temperature alerts: Gmail, Telegram message, ntfy push and Telegram voice call.

One rule at a time (NOTIFICATION_MODE), so an event is never announced twice:
- incident (default): 2-8 °C incidents, one message at opening, at each escalation and at closure;
- demo25: the 25 °C demonstration of the alerts TP, when the threshold is exceeded or the trend
  predicts it soon. Threshold and cooldown live in AlertSettings.
/silence (Telegram) pauses both. Notifications never change measures or incidents.

Each channel is enabled only when its settings are filled in .env, and each runs
independently, so a failing channel never prevents the others from sending.
"""

import logging
import threading
from datetime import timedelta

import requests
import telebot
from django.conf import settings
from django.core.cache import cache
from django.core.mail import send_mail

from .compliance import MAX_OK, MIN_OK
from .escalation import roles_sollicites
from .metrics import predict_crossing
from .models import AlertSettings, Dht11, Operateur
from .templatetags.incidents import duree

logger = logging.getLogger(__name__)



def timeout():
    """Seconds per channel. Short when the board is waiting for its answer (ALERTS_ASYNC=False)."""
    return 10 if settings.ALERTS_ASYNC else 2


def telegram_bot(token):
    return telebot.TeleBot(token, threaded=False)  # only sends: no need for its worker threads


COOLDOWN_CACHE_KEY = "dht-alert-cooldown"
PREDICTION_CACHE_KEY = "dht-prediction-cooldown"
PREDICTION_WINDOW_MINUTES = 15


def send_email(message):
    send_mail(
        subject="Alerte Temperature",
        message=message,
        from_email=None,  # DEFAULT_FROM_EMAIL
        recipient_list=settings.ALERT_EMAIL_RECIPIENTS,
        fail_silently=False,
    )


def send_telegram(message):
    telegram_bot(settings.TELEGRAM_TOKEN).send_message(settings.TELEGRAM_CHAT_ID, message, timeout=timeout())


def send_ntfy(message):
    response = requests.post(
        f"{settings.NTFY_SERVER}/{settings.NTFY_TOPIC}",
        data=message.encode("utf-8"),
        headers={"Title": "Cold Chain", "Priority": "urgent", "Tags": "thermometer,warning"},
        timeout=timeout(),
    )
    response.raise_for_status()


def send_telegram_call(message):
    # CallMeBot reads the text aloud during a Telegram voice call (max 256 chars).
    response = requests.get(
        "https://api.callmebot.com/start.php",
        params={
            "user": settings.CALLMEBOT_TELEGRAM_USER,
            "text": message[:256],
            "lang": "fr-FR-Standard-A",
            "rpt": 2,
        },
        timeout=30 if settings.ALERTS_ASYNC else timeout(),
    )
    response.raise_for_status()


def enabled_channels():
    """Channels whose credentials are configured, as (name, sender) pairs."""
    channels = []
    if settings.ALERT_EMAIL_RECIPIENTS:
        channels.append(("email", send_email))
    if settings.TELEGRAM_TOKEN and settings.TELEGRAM_CHAT_ID:
        channels.append(("telegram", send_telegram))
    if settings.NTFY_TOPIC:
        channels.append(("ntfy", send_ntfy))
    if settings.CALLMEBOT_TELEGRAM_USER:
        channels.append(("telegram_call", send_telegram_call))
    return channels


def operator_channel(operator):
    """The operator's own Telegram bot (token and chat id of the TP final)."""
    def send_personal(message):
        telegram_bot(operator.token_telegram).send_message(operator.chat_id_telegram, message, timeout=timeout())
    return f"telegram {operator.role}", send_personal


def dispatch(message, operators=()):
    if not settings.NOTIFICATIONS_ENABLED:
        logger.info("Notifications disabled, not sent: %s", message)
        return
    for name, sender in [*enabled_channels(), *map(operator_channel, operators)]:
        try:
            sender(message)
            logger.info("Alert sent via %s", name)
        except Exception as error:
            # Never the exception itself: its message holds the address, so the bot token.
            code = getattr(getattr(error, "response", None), "status_code", None) or getattr(error, "error_code", None)
            logger.error("Alert via %s failed (%s)", name, f"{type(error).__name__} {code or ''}".strip())


def cooldown_allows(key, cooldown):
    if cooldown <= 0:
        return True
    # cache.add only succeeds when the key is absent, i.e. the cooldown has expired.
    return cache.add(key, True, timeout=cooldown)


def send(message, operators=()):
    if settings.ALERTS_ASYNC:
        threading.Thread(target=dispatch, args=(message, operators), daemon=True).start()
    else:
        dispatch(message, operators)


def notifier_mesure(measure):
    """Notifications for a stored measure, HTTP or MQTT. A failure is logged, never raised: the
    measure is already in the database, so the board must still receive its answer."""
    demo = settings.NOTIFICATION_MODE == "demo25"
    for notify in (notify_if_too_hot, notify_if_rising) if demo else (notify_incident,):
        try:
            notify(measure)
        except Exception:
            logger.exception("Notification failed for measure %s", measure.pk)


def notify_incident(measure):
    """Announce an opening, an escalation or a closure. Returns True if a message was sent."""
    incident = measure.evenement
    if incident is None or AlertSettings.load().is_silenced:
        return False
    # The counter may have moved since: it is read from the object of this measure's transaction.
    roles = roles_sollicites(incident.compteur)
    operators = list(Operateur.objects.filter(role__in=roles).exclude(token_telegram="").exclude(chat_id_telegram=""))
    t = f"{measure.temperature:.1f}".replace(".", ",")
    if not incident.en_cours:
        text = f"Incident {incident.pk} clôturé : retour à {t} °C. Durée {duree(incident.duree)}."
    else:
        role = Operateur.Role(roles[-1]).label
        what = "ouvert" if incident.compteur == 1 else f"toujours en cours ({incident.compteur} mesures hors plage)"
        text = (f"Incident {incident.pk} {what} : {t} °C, plage normale {MIN_OK:g} à {MAX_OK:g} °C. "
                f"Intervention demandée : {role}.")
    send(text, operators)
    return True


def notify_if_too_hot(measure):
    """Send an alert when the measure exceeds the threshold. Returns True if one was sent."""
    config = AlertSettings.load()
    if measure.temperature <= config.threshold or config.is_silenced:
        return False
    if not cooldown_allows(COOLDOWN_CACHE_KEY, config.cooldown_seconds):
        return False
    send(
        f"Alerte ! Temperature = {measure.temperature} °C "
        f"(seuil de notification {config.threshold} °C), humidite = {measure.humidity} %"
    )
    return True


def notify_if_rising(measure):
    """Early warning when the recent trend reaches the threshold soon. Returns True if sent."""
    minutes = settings.ALERT_PREDICTION_MINUTES
    config = AlertSettings.load()
    if minutes <= 0 or measure.temperature > config.threshold or config.is_silenced:
        return False
    window_start = measure.date - timedelta(minutes=PREDICTION_WINDOW_MINUTES)
    points = list(
        Dht11.objects.filter(date__gte=window_start, date__lte=measure.date)
        .order_by("date")
        .values_list("date", "temperature")
    )
    prediction = predict_crossing(points, config.threshold)
    if not prediction or prediction["eta_minutes"] is None or prediction["eta_minutes"] > minutes:
        return False
    # At least 10 min between two predictions, even when the alert cooldown is 0 (demo mode).
    if not cooldown_allows(PREDICTION_CACHE_KEY, max(config.cooldown_seconds, 600)):
        return False
    send(
        f"Prevision : seuil de notification de {config.threshold} °C atteint dans ~{prediction['eta_minutes']} min "
        f"(tendance +{prediction['slope_per_hour']} °C/h, actuellement {measure.temperature} °C)"
    )
    return True

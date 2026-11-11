"""Temperature alerts: Gmail, Telegram message, ntfy push and Telegram voice call.

Two triggers: the threshold is exceeded, or the trend predicts it will be soon.
/silence (Telegram) pauses both; threshold and cooldown live in AlertSettings.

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

from .metrics import predict_crossing
from .models import AlertSettings, Dht11

logger = logging.getLogger(__name__)

HTTP_TIMEOUT = 10  # seconds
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
    bot = telebot.TeleBot(settings.TELEGRAM_TOKEN)
    bot.send_message(settings.TELEGRAM_CHAT_ID, message)


def send_ntfy(message):
    response = requests.post(
        f"{settings.NTFY_SERVER}/{settings.NTFY_TOPIC}",
        data=message.encode("utf-8"),
        headers={"Title": "Cold Chain", "Priority": "urgent", "Tags": "thermometer,warning"},
        timeout=HTTP_TIMEOUT,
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
        timeout=30,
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


def dispatch(message):
    for name, sender in enabled_channels():
        try:
            sender(message)
            logger.info("Alert sent via %s", name)
        except Exception:
            logger.exception("Alert via %s failed", name)


def cooldown_allows(key, cooldown):
    if cooldown <= 0:
        return True
    # cache.add only succeeds when the key is absent, i.e. the cooldown has expired.
    return cache.add(key, True, timeout=cooldown)


def send(message):
    if settings.ALERTS_ASYNC:
        threading.Thread(target=dispatch, args=(message,), daemon=True).start()
    else:
        dispatch(message)


def notify_if_too_hot(measure):
    """Send an alert when the measure exceeds the threshold. Returns True if one was sent."""
    config = AlertSettings.load()
    if measure.temperature <= config.threshold or config.is_silenced:
        return False
    if not cooldown_allows(COOLDOWN_CACHE_KEY, config.cooldown_seconds):
        return False
    send(
        f"Alerte ! Temperature = {measure.temperature} °C "
        f"(seuil {config.threshold} °C), humidite = {measure.humidity} %"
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
        f"Prevision : seuil de {config.threshold} °C atteint dans ~{prediction['eta_minutes']} min "
        f"(tendance +{prediction['slope_per_hour']} °C/h, actuellement {measure.temperature} °C)"
    )
    return True

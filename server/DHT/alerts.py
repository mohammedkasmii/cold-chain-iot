"""Temperature alerts: Gmail, Telegram message, ntfy push and Telegram voice call.

Each channel is enabled only when its settings are filled in .env, and each runs
independently, so a failing channel never prevents the others from sending.
"""

import logging
import threading

import requests
import telebot
from django.conf import settings
from django.core.cache import cache
from django.core.mail import send_mail

logger = logging.getLogger(__name__)

HTTP_TIMEOUT = 10  # seconds
COOLDOWN_CACHE_KEY = "dht-alert-cooldown"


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


def cooldown_allows_alert():
    cooldown = settings.ALERT_COOLDOWN_SECONDS
    if cooldown <= 0:
        return True
    # cache.add only succeeds when the key is absent, i.e. the cooldown has expired.
    return cache.add(COOLDOWN_CACHE_KEY, True, timeout=cooldown)


def notify_if_too_hot(measure):
    """Send an alert when the measure exceeds the threshold. Returns True if one was sent."""
    if measure.temperature <= settings.ALERT_TEMPERATURE_THRESHOLD:
        return False
    if not cooldown_allows_alert():
        return False

    message = (
        f"Alerte ! Temperature = {measure.temperature} °C "
        f"(seuil {settings.ALERT_TEMPERATURE_THRESHOLD} °C), humidite = {measure.humidity} %"
    )
    if settings.ALERTS_ASYNC:
        threading.Thread(target=dispatch, args=(message,), daemon=True).start()
    else:
        dispatch(message)
    return True

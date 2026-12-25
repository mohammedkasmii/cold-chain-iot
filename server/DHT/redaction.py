"""Hide credentials in log lines, exception messages and tracebacks included.

Libraries put the full address in their errors, and Telegram's holds the bot token.
"""

import logging
import re
from urllib.parse import quote

from django.conf import settings

SECRET_SETTINGS = (
    "SECRET_KEY", "DEVICE_API_KEY", "TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID", "GMAIL_APP_PASSWORD", "EMAIL_HOST_PASSWORD",
    "NTFY_TOPIC", "CALLMEBOT_TELEGRAM_USER", "MQTT_PASSWORD",
)
BOT_TOKEN = re.compile(r"\d{5,}:[\w-]{20,}|(?<=/bot)[^/\s]+(?=/)")  # also the operators' own, stored in the database


def redact(text):
    values = {str(getattr(settings, name, "") or "") for name in SECRET_SETTINGS}
    for value in sorted((v for v in values if len(v) >= 6), key=len, reverse=True):  # shorter: a placeholder
        text = text.replace(value, "***").replace(quote(value, safe=""), "***")
    return BOT_TOKEN.sub("***", text)


class RedactingFormatter(logging.Formatter):
    def format(self, record):
        return redact(super().format(record))

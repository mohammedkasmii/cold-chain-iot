"""Credentials never reach the logs, even inside an exception message or a traceback."""

import io
import logging
from unittest.mock import patch

import requests
import telebot
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, override_settings

from . import alerts
from .models import Operateur

TOKEN = "123456789:FAKE-token_for-tests-only-abcdefghi"
OPERATOR_TOKEN = "987654321:FAKE-operator_token-abcdefghijklmn"
SECRETS = {
    "TELEGRAM_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": "5550001234", "NTFY_TOPIC": "fake-private-topic",
    "CALLMEBOT_TELEGRAM_USER": "@fakeuser", "GMAIL_APP_PASSWORD": "fake app password", "DEVICE_API_KEY": "fake-device-key",
}


def refused(method, url, **kwargs):
    """What requests raises without a network: the message holds the full address."""
    full = requests.Request(method, url, params=kwargs.get("params")).prepare().url
    raise requests.ConnectionError(f"Max retries exceeded with url: {full}")


@override_settings(NOTIFICATIONS_ENABLED=True, ALERTS_ASYNC=False, ALERT_EMAIL_RECIPIENTS=[], **SECRETS)
class CredentialsInLogsTests(SimpleTestCase):
    def setUp(self):
        # What the real handlers write: the project's console and the Telegram library's own handler.
        self.output = io.StringIO()
        for handler in {*logging.getLogger("DHT").handlers, *telebot.logger.handlers}:
            self.addCleanup(handler.setStream, handler.setStream(self.output))
        patcher = patch("requests.sessions.Session.request", lambda session, method, url, **kwargs: refused(method, url, **kwargs))
        patcher.start()
        self.addCleanup(patcher.stop)

    def assertNoSecret(self):
        written = self.output.getvalue()
        self.assertTrue(written)
        for secret in (*SECRETS.values(), OPERATOR_TOKEN, "%40fakeuser"):
            self.assertNotIn(secret, written)
        return written

    def test_failed_channels(self):
        operator = Operateur(role="TECH", token_telegram=OPERATOR_TOKEN, chat_id_telegram="1")
        alerts.dispatch("message", [operator])
        written = self.assertNoSecret()
        for name in ("telegram", "ntfy", "telegram_call", "telegram TECH"):
            self.assertIn(f"Alert via {name} failed (ConnectionError", written)

    def test_answer_code_is_kept_for_diagnosis(self):
        answer = requests.Response()
        answer.status_code = 401
        with patch.object(alerts, "send_telegram", side_effect=requests.HTTPError(f"401 for url /bot{TOKEN}/", response=answer)):
            alerts.dispatch("message")
        self.assertIn("Alert via telegram failed (HTTPError 401)", self.assertNoSecret())

    def test_traceback_and_chained_exception_of_any_project_logger(self):
        try:
            try:
                raise ValueError(f"https://api.telegram.org/bot{OPERATOR_TOKEN}/sendMessage")
            except ValueError as error:
                raise RuntimeError(f"{TOKEN} fake-private-topic %40fakeuser fake app password fake-device-key") from error
        except RuntimeError:
            logging.getLogger("DHT.telegram").exception("Failed for %s", TOKEN)
        self.assertIn("RuntimeError", self.assertNoSecret())

    def test_telegram_bot_command(self):
        def polling(bot, **kwargs):
            telebot.logger.error("Polling exception: https://api.telegram.org/bot%s/getUpdates", TOKEN)

        with patch.object(telebot.TeleBot, "set_my_commands"), patch.object(telebot.TeleBot, "infinity_polling", polling):
            call_command("telegram_bot", stdout=io.StringIO())
        self.assertIn("Polling exception", self.assertNoSecret())

    def test_telegram_bot_start_without_network(self):
        with self.assertRaises(CommandError) as caught:
            call_command("telegram_bot", stdout=io.StringIO())
        self.assertNotIn(TOKEN, str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)  # --traceback would print it

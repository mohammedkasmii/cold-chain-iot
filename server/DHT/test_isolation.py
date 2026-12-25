"""The test run itself can never reach Gmail, Telegram, ntfy or CallMeBot (see testing.IsolatedRunner)."""

import smtplib
import socket
import unittest

import requests
import telebot
from django.conf import settings
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from . import alerts
from .models import Dht11
from .testing import IsolatedRunner, expected_attempts, make_operator

# Credentials that look valid, and notifications on: the situation that once sent real messages.
CONFIGURED = dict(
    NOTIFICATIONS_ENABLED=True, ALERTS_ASYNC=False, TELEGRAM_TOKEN="123456789:FAKE-token_for-tests-only-abcdefghi",
    TELEGRAM_CHAT_ID="1", NTFY_TOPIC="fake-topic", CALLMEBOT_TELEGRAM_USER="@", ALERT_EMAIL_RECIPIENTS=["a@example.com"],
)


class IsolationTests(TestCase):
    def test_no_channel_is_configured_by_default(self):
        self.assertFalse(settings.NOTIFICATIONS_ENABLED)
        self.assertEqual(alerts.enabled_channels(), [])

    def test_every_way_out_is_closed(self):
        calls = {
            "smtp.gmail.com": lambda: smtplib.SMTP("smtp.gmail.com", 587, timeout=2),
            "api.telegram.org": lambda: telebot.TeleBot(CONFIGURED["TELEGRAM_TOKEN"], threaded=False).get_me(),
            "ntfy.sh": lambda: requests.get("https://ntfy.sh/", timeout=2),
            "api.callmebot.com": lambda: requests.get("https://api.callmebot.com/", timeout=2),
            "192.0.2.1": lambda: socket.create_connection(("192.0.2.1", 443), 2),
        }
        for host, call in calls.items():
            with self.subTest(host):
                with expected_attempts() as attempts, self.assertRaises(Exception):
                    call()
                self.assertEqual(set(attempts), {host})

    def test_an_attempt_fails_the_run_even_if_the_code_hides_it(self):
        with expected_attempts():
            try:
                socket.create_connection(("api.telegram.org", 443), 2)
            except OSError:
                pass
            self.assertEqual(IsolatedRunner(verbosity=0).suite_result(None, unittest.TestResult()), 1)

    def test_this_computer_stays_reachable(self):
        with socket.create_server(("127.0.0.1", 0)) as server:
            socket.create_connection(server.getsockname(), 2).close()

    @override_settings(**CONFIGURED)
    def test_configured_channels_are_tried_but_nothing_leaves(self):
        operator = make_operator("TECH")
        operator.token_telegram, operator.chat_id_telegram = CONFIGURED["TELEGRAM_TOKEN"], "2"
        operator.save()
        with expected_attempts() as attempts, self.assertLogs("DHT", "INFO") as logs:
            response = self.client.post(reverse("dht-create"), {"temperature": 20, "humidity": 50}, "application/json")
        self.assertEqual((response.status_code, Dht11.objects.count()), (201, 1))  # the measure is kept
        self.assertEqual(set(attempts), {"api.telegram.org", "ntfy.sh", "api.callmebot.com"})
        self.assertEqual(len(mail.outbox), 1)  # Django keeps test e-mails in memory
        failed = [line for line in logs.output if " failed (" in line]
        self.assertEqual(len(failed), 4, logs.output)  # Telegram, ntfy, call, the operator's own bot

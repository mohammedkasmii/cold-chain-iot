"""Final acceptance: notification delivery, forecast at the limits, DEBUG exposure, public lot page."""

from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from . import alerts, forecast
from .models import Batch, Dht11, Operateur
from .services import enregistrer_mesure
from .test_forecast import FakeModel
from .testing import make_operator

CHANNELS = dict(TELEGRAM_TOKEN="t", TELEGRAM_CHAT_ID="c", NTFY_TOPIC="n", CALLMEBOT_TELEGRAM_USER="@u",
                ALERT_EMAIL_RECIPIENTS=["a@example.com"])


@override_settings(**CHANNELS)
class DeliveryTests(TestCase):
    """Only the libraries that open connections are replaced."""

    def setUp(self):
        for name in ("telebot.TeleBot", "requests.post", "requests.get", "send_mail"):
            patcher = patch(f"DHT.alerts.{name}")
            setattr(self, name.split(".")[-1], patcher.start())
            self.addCleanup(patcher.stop)
        make_operator("TECH")
        Operateur.objects.update(token_telegram="personal", chat_id_telegram="1")

    def open_incident(self):
        alerts.notifier_mesure(enregistrer_mesure(9, 50))

    @override_settings(NOTIFICATIONS_ENABLED=False, ALERTS_ASYNC=False)
    def test_master_switch_stops_every_channel_and_personal_bots(self):
        self.open_incident()
        for sender in (self.TeleBot, self.post, self.get, self.send_mail):
            sender.assert_not_called()

    @override_settings(NOTIFICATIONS_ENABLED=True, ALERTS_ASYNC=False)
    def test_request_mode_uses_no_thread_and_short_timeouts(self):
        """Some hosts (PythonAnywhere) have no threads in web apps; the board waits 5 s for its answer."""
        with patch("DHT.alerts.threading.Thread") as thread:
            self.open_incident()
        thread.assert_not_called()
        self.assertEqual(self.TeleBot.call_count, 2)  # shared bot and personal bot
        for call in self.TeleBot.call_args_list:
            self.assertIs(call.kwargs["threaded"], False)  # TeleBot starts threads by default
        for sent in (self.TeleBot.return_value.send_message, self.post, self.get):
            self.assertLessEqual(sent.call_args.kwargs["timeout"], 2)


class BorderlineForecastTests(TestCase):
    def result(self, value):
        now = 5.0
        with patch("DHT.forecast.minute_average", side_effect=[now] * 4 + [65.0]), \
                patch("DHT.forecast.load_model", return_value=FakeModel(value)):
            Dht11.objects.create(temperature=now, humidity=65)
            return forecast.forecast()

    def test_status_follows_the_model_not_the_rounding(self):
        for value, side in ((8.0, None), (8.003, "high"), (8.0004, "high"), (7.9996, None), (1.996, "low"), (2, None)):
            with self.subTest(value):
                result = self.result(value)
                self.assertEqual((result["risk"], result["side"]), (side is not None, side))

    def test_borderline_is_flagged_when_the_shown_value_looks_compliant(self):
        self.assertTrue(self.result(8.003)["borderline"])
        self.assertFalse(self.result(8.4)["borderline"])
        self.assertFalse(self.result(7.999)["borderline"])


@override_settings(ALLOWED_HOSTS=["*"])
class DebugExposureTests(TestCase):
    def status(self, host):
        return self.client.get(reverse("login"), headers={"host": host}).status_code

    @override_settings(DEBUG=True)
    def test_debug_answers_only_on_a_local_network(self):
        for host in ("127.0.0.1:8000", "localhost", "192.168.11.118:8000", "10.0.0.5", "[::1]:8000", "testserver"):
            self.assertEqual(self.status(host), 200, host)
        for host in ("coldchain.example", "user.pythonanywhere.com", "8.8.8.8"):
            self.assertEqual(self.status(host), 403, host)

    @override_settings(DEBUG=False)
    def test_no_effect_in_production(self):
        self.assertEqual(self.status("coldchain.example"), 200)


@override_settings(PUBLIC_BASE_URL="")
class PublicLotTests(TestCase):
    def test_visitor_sees_no_notes_no_server_advice_and_page_is_not_indexed(self):
        lot = Batch.objects.create(name="Lot A", notes="note interne")
        response = self.client.get(lot.get_absolute_url(), headers={"host": "localhost"})
        self.assertNotContains(response, "note interne")
        self.assertNotContains(response, ".env")
        self.assertEqual(response["X-Robots-Tag"], "noindex")
        self.client.force_login(User.objects.create_user("admin", is_staff=True))
        self.assertContains(self.client.get(lot.get_absolute_url(), headers={"host": "localhost"}), ".env")


class StaticVersionTests(TestCase):
    def test_updated_files_get_a_new_address(self):
        """Without it, a browser that knows the site keeps the old stylesheet after an update."""
        page = self.client.get(reverse("login"), headers={"host": "localhost"}).content.decode()
        self.assertRegex(page, r"DHT/dashboard\.css\?v=\d+")
        worker = self.client.get(reverse("service-worker"), headers={"host": "localhost"}).content.decode()
        self.assertRegex(worker, r"DHT/dashboard\.css\?v=\d+")
        self.assertIn("url.pathname + url.search", worker)

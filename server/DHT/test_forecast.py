"""Phase 5: AI forecast at 15 minutes and incident notifications."""

from datetime import timedelta
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import forecast
from .models import AlertSettings, Dht11, Incident, Operateur
from .services import enregistrer_mesure
from .testing import FileDatabaseTestCase, NoNotifications, make_operator


class FakeModel:
    """Returns a chosen value and records the features it received."""

    def __init__(self, value):
        self.value = value

    def predict(self, rows):
        self.rows = rows
        return [self.value]


class ForecastTests(NoNotifications, TestCase):
    def history(self, temperature=lambda minute: 5.0, humidity=65.0, minutes=16, skip=(), end=0):
        """One measure every 10 s; `minute` is the age in minutes."""
        now = timezone.now()
        for i in range(minutes * 6):
            age = i / 6
            if int(age) in skip:
                continue
            row = Dht11.objects.create(temperature=temperature(age), humidity=humidity)
            Dht11.objects.filter(pk=row.pk).update(date=now - timedelta(minutes=age + end))

    def run_with(self, value):
        self.model = FakeModel(value)
        with patch("DHT.forecast.load_model", return_value=self.model):
            return forecast.forecast()

    def assertUnavailable(self, reason):
        with patch("DHT.forecast.load_model") as load:
            result = forecast.forecast()
        self.assertEqual((result["state"], result["reason"], result["temperature"]), ("unavailable", reason, None))
        load.assert_not_called()

    def test_features_are_one_minute_averages(self):
        self.history(lambda age: 4.0 if age < 1 else 7.0 if 5 <= age < 6 else 6.0 if 10 <= age < 11
                     else 5.0 if 15 <= age < 16 else 11.0)
        self.run_with(5)
        self.assertEqual([round(v, 3) for v in self.model.rows[0]], [4.0, 65.0, 7.0, 6.0, 5.0])

    def test_risk_when_forecast_leaves_the_range(self):
        self.history()
        for value, risk in ((8.0, False), (8.01, True), (2.0, False), (1.99, True), (5, False)):
            with self.subTest(value):
                result = self.run_with(value)
                self.assertEqual((result["state"], result["risk"]), ("ok", risk))

    def test_forecast_never_creates_an_incident_or_a_notification(self):
        self.history()
        self.assertTrue(self.run_with(10)["risk"])
        self.assertFalse(Incident.objects.exists())
        self.dispatch.assert_not_called()

    def test_no_preventive_status_once_the_temperature_is_already_out(self):
        self.history(lambda age: 9.0)
        self.assertFalse(self.run_with(10)["risk"])

    def test_no_measure(self):
        self.assertUnavailable("history")

    def test_insufficient_history(self):
        self.history(minutes=14)
        self.assertUnavailable("history")

    def test_missing_minute_is_not_invented(self):
        self.history(skip=(9, 10, 11))
        self.assertUnavailable("gap")

    def test_stale_data(self):
        self.history(end=10)
        self.assertUnavailable("offline")

    def test_room_temperature_is_out_of_the_training_range(self):
        self.history(lambda age: 15.0)
        self.assertUnavailable("domain")

    def test_past_values_and_humidity_are_checked_too(self):
        self.history(lambda age: 5.0 if age < 9 else 12.5)
        self.assertUnavailable("domain")
        Dht11.objects.all().delete()
        self.history(humidity=30.0)
        self.assertUnavailable("domain")

    def test_broken_model_does_not_break_the_dashboard(self):
        self.history()
        self.client.force_login(make_operator("TECH").user)
        with patch("DHT.forecast.load_model", side_effect=OSError("missing")), self.assertLogs("DHT", "ERROR"):
            response = self.client.get(reverse("dashboard-data"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["forecast"]["reason"], "model")

    def test_real_model_through_the_dashboard(self):
        self.history()
        self.client.force_login(make_operator("TECH").user)
        result = self.client.get(reverse("dashboard-data")).json()["forecast"]
        self.assertEqual((result["state"], result["minutes"]), ("ok", 15))
        self.assertTrue(3.3 <= result["temperature"] <= 11.8)


class ModelFileTests(SimpleTestCase):
    def test_modified_file_is_refused(self):
        forecast.load_model.cache_clear()
        self.addCleanup(forecast.load_model.cache_clear)
        with patch.dict(forecast.DESCRIPTION, {"model_sha256": "0" * 64}), self.assertRaises(ValueError):
            forecast.load_model()

    def test_other_library_version_is_refused(self):
        forecast.load_model.cache_clear()
        self.addCleanup(forecast.load_model.cache_clear)
        with patch.dict(forecast.DESCRIPTION, {"sklearn": "0.1"}), self.assertRaises(ValueError):
            forecast.load_model()


class IncidentNotificationTests(NoNotifications, TestCase):
    def post(self, *temperatures):
        for t in temperatures:
            response = self.client.post(
                reverse("dht-create"), {"temperature": t, "humidity": 50}, content_type="application/json")
            self.assertEqual(response.status_code, 201)

    def messages(self):
        return [call.args[0] for call in self.dispatch.call_args_list]

    def test_one_message_per_step(self):
        self.post(5, *[9] * 12, 5, 5)
        opened, manager, ceo, resolved = self.messages()
        self.assertIn("ouvert", opened)
        self.assertIn("Technicien", opened)
        self.assertIn("Manager", manager)
        self.assertIn("Direction", ceo)
        self.assertIn("clôturé", resolved)

    def test_second_incident_notifies_again(self):
        self.post(9, 5, 1)
        self.assertEqual(len(self.messages()), 3)

    def test_demo_rule_does_not_add_a_message(self):
        self.post(30, 30)
        self.assertEqual(len(self.messages()), 1)

    @override_settings(NOTIFICATION_MODE="demo25")
    def test_demo_mode_only_applies_the_25_degree_rule(self):
        self.post(9, 20)
        self.dispatch.assert_not_called()
        self.post(30)
        self.assertIn("seuil de notification", self.messages()[0])

    def test_silence_applies(self):
        config = AlertSettings.load()
        config.silenced_until = timezone.now() + timedelta(hours=1)
        config.save()
        self.post(9, 5)
        self.dispatch.assert_not_called()

    def test_failure_keeps_measure_and_answer(self):
        self.dispatch.side_effect = RuntimeError("boom")
        with self.assertLogs("DHT", "ERROR"):
            self.post(9)
        self.assertEqual(Incident.objects.get().compteur, 1)

    def test_message_has_no_comment_or_phone(self):
        make_operator("TECH")
        self.post(9)
        self.assertNotIn("0600000000", self.messages()[0])


@override_settings(ALERTS_ASYNC=False, NOTIFICATIONS_ENABLED=True)
class PersonalTelegramTests(TestCase):
    """The operator's own bot (token_telegram, chat_id_telegram of the TP final)."""

    def test_only_the_solicited_operator_receives_it(self):
        for role in ("TECH", "MANAGER"):
            make_operator(role)
            Operateur.objects.filter(role=role).update(token_telegram=f"token-{role}", chat_id_telegram=f"chat-{role}")
        with patch("DHT.alerts.enabled_channels", return_value=[]), patch("DHT.alerts.telebot.TeleBot") as bot:
            from .alerts import notifier_mesure
            for expected in ({"TECH"}, set(), set(), {"TECH", "MANAGER"}):
                bot.reset_mock()
                notifier_mesure(enregistrer_mesure(9, 50))
                self.assertEqual({c.args[0] for c in bot.call_args_list}, {f"token-{r}" for r in expected})
                self.assertEqual(bot.call_count, len(expected))


class ConcurrentNotificationTests(FileDatabaseTestCase):
    def test_simultaneous_measures_do_not_duplicate(self):
        def post():
            return self.client_class().post(
                reverse("dht-create"), {"temperature": 9, "humidity": 50}, content_type="application/json").status_code
        self.assertEqual(self.together([post] * 8), [201] * 8)
        self.assertEqual(self.dispatch.call_count, 3)  # counters 1, 4 and 7

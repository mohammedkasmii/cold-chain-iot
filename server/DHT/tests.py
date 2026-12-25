import json
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from . import telegram_commands
from .batches import batch_report
from .chart_image import render_chart_png
from .dashboard import MAX_POINTS
from .metrics import dew_point, episodes, mean_kinetic_temperature, predict_crossing, time_out_of_range_seconds
from .models import AlertSettings, Batch, Dht11
from .testing import NoNotifications


class DhtApiTests(NoNotifications, APITestCase):
    def test_post_valid_measure_returns_201_and_saves(self):
        response = self.client.post(
            reverse("dht-create"), {"temperature": 24.5, "humidity": 54.0}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Dht11.objects.count(), 1)
        self.assertIn("date", response.data)

    def test_post_missing_field_returns_400(self):
        response = self.client.post(reverse("dht-create"), {"temperature": 24.5}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_post_out_of_range_humidity_returns_400(self):
        response = self.client.post(
            reverse("dht-create"), {"temperature": 24.5, "humidity": 150}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_post_boolean_is_not_a_measure(self):
        response = self.client.post(reverse("dht-create"), {"temperature": True, "humidity": 50}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_client_cannot_set_date(self):
        self.client.post(
            reverse("dht-create"),
            {"temperature": 20, "humidity": 40, "date": "2000-01-01T00:00:00Z"},
            format="json",
        )
        self.assertNotEqual(Dht11.objects.get().date.year, 2000)

    def test_list_returns_measures_newest_first(self):
        self.client.force_login(User.objects.create_user("lecteur"))
        Dht11.objects.create(temperature=20, humidity=40)
        Dht11.objects.create(temperature=21, humidity=41)
        response = self.client.get(reverse("dht-list"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual([m["temperature"] for m in response.data["data"]], [21, 20])

    def test_wrong_methods_return_405(self):
        self.client.force_login(User.objects.create_user("lecteur"))
        self.assertEqual(
            self.client.post(reverse("dht-list"), {}).status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )
        self.assertEqual(
            self.client.get(reverse("dht-create")).status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )


ALL_CHANNELS = dict(
    ALERTS_ASYNC=False,
    ALERT_TEMPERATURE_THRESHOLD=25,
    ALERT_COOLDOWN_SECONDS=0,
    ALERT_EMAIL_RECIPIENTS=["dest@example.com"],
    TELEGRAM_TOKEN="token",
    TELEGRAM_CHAT_ID="42",
    NTFY_TOPIC="topic",
    CALLMEBOT_TELEGRAM_USER="@user",
)


@override_settings(**ALL_CHANNELS, NOTIFICATIONS_ENABLED=True, NOTIFICATION_MODE="demo25")
class AlertTests(APITestCase):
    def setUp(self):
        cache.clear()
        patchers = {
            name: patch(f"DHT.alerts.send_{name}")
            for name in ["email", "telegram", "ntfy", "telegram_call"]
        }
        self.senders = {name: p.start() for name, p in patchers.items()}
        for p in patchers.values():
            self.addCleanup(p.stop)

    def post(self, temperature):
        return self.client.post(
            reverse("dht-create"), {"temperature": temperature, "humidity": 50}, format="json"
        )

    def test_professor_table_20_25_30(self):
        for temperature, expected_calls in [(20, 0), (25, 0), (30, 1)]:
            self.assertEqual(self.post(temperature).status_code, status.HTTP_201_CREATED)
            for sender in self.senders.values():
                self.assertEqual(sender.call_count, expected_calls, temperature)

    def test_message_contains_temperature(self):
        self.post(30)
        self.assertIn("30.0 °C", self.senders["telegram"].call_args.args[0])

    def test_failing_channel_does_not_block_others(self):
        self.senders["email"].side_effect = OSError("SMTP down")
        self.assertEqual(self.post(30).status_code, status.HTTP_201_CREATED)
        for name in ["telegram", "ntfy", "telegram_call"]:
            self.senders[name].assert_called_once()

    @override_settings(ALERT_COOLDOWN_SECONDS=600)
    def test_cooldown_suppresses_repeated_alerts(self):
        self.post(30)
        self.post(31)
        self.senders["telegram"].assert_called_once()

    @override_settings(CALLMEBOT_TELEGRAM_USER="", NTFY_TOPIC="")
    def test_unconfigured_channels_are_skipped(self):
        self.post(30)
        self.senders["ntfy"].assert_not_called()
        self.senders["telegram_call"].assert_not_called()
        self.senders["email"].assert_called_once()


@override_settings(ALERT_TEMPERATURE_THRESHOLD=25, SENSOR_OFFLINE_AFTER_SECONDS=30)
class DashboardTests(APITestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user("lecteur"))

    def make(self, temperature, minutes_ago, humidity=50):
        measure = Dht11.objects.create(temperature=temperature, humidity=humidity)
        Dht11.objects.filter(pk=measure.pk).update(date=timezone.now() - timedelta(minutes=minutes_ago))
        return measure

    def get_data(self, period="24h"):
        response = self.client.get(reverse("dashboard-data"), {"period": period})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return response.data

    def test_empty_database(self):
        data = self.get_data()
        self.assertIsNone(data["latest"])
        self.assertFalse(data["sensor_online"])
        self.assertEqual(data["series"], [])
        self.assertEqual(data["stats"]["count"], 0)

    def test_latest_stats_and_online_state(self):
        self.make(20, minutes_ago=10)
        self.make(30, minutes_ago=0)
        data = self.get_data()
        self.assertEqual(data["latest"]["temperature"], 30)
        self.assertTrue(data["sensor_online"])
        self.assertEqual(data["stats"]["temperature_min"], 20)
        self.assertEqual(data["stats"]["temperature_max"], 30)
        self.assertEqual(data["stats"]["temperature_avg"], 25)

    def test_sensor_offline_when_last_measure_is_old(self):
        self.make(20, minutes_ago=5)
        self.assertFalse(self.get_data()["sensor_online"])

    def test_period_filters_old_measures(self):
        self.make(20, minutes_ago=120)
        self.make(21, minutes_ago=5)
        self.assertEqual(self.get_data("1h")["stats"]["count"], 1)
        self.assertEqual(self.get_data("24h")["stats"]["count"], 2)

    def test_unknown_period_falls_back_to_24h(self):
        self.assertEqual(self.get_data("forever")["period"], "24h")

    def test_series_is_downsampled(self):
        now = timezone.now()
        Dht11.objects.bulk_create(Dht11(temperature=20, humidity=50) for _ in range(1000))
        for i, pk in enumerate(Dht11.objects.values_list("pk", flat=True)):
            Dht11.objects.filter(pk=pk).update(date=now - timedelta(seconds=i * 80))
        self.assertLessEqual(len(self.get_data("24h")["series"]), MAX_POINTS + 1)

    def test_alert_episodes(self):
        for minutes_ago, temperature in [(50, 5), (40, 9), (35, 11), (30, 6), (10, 1)]:
            self.make(temperature, minutes_ago)
        episodes = self.get_data()["episodes"]
        self.assertEqual(len(episodes), 2)
        self.assertTrue(episodes[0]["ongoing"])  # newest first, still outside 2-8 °C
        self.assertEqual(episodes[0]["min"], 1)
        self.assertEqual(episodes[1]["peak"], 11)
        self.assertEqual(episodes[1]["count"], 2)
        self.assertFalse(episodes[1]["ongoing"])

    def test_export_csv(self):
        self.make(21.5, minutes_ago=1, humidity=40)
        response = self.client.get(reverse("export-csv"), {"period": "1h"})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("attachment", response["Content-Disposition"])
        lines = response.content.decode("utf-8-sig").strip().splitlines()
        self.assertEqual(lines[0], "id;date;temperature_c;humidite_pct")
        self.assertTrue(lines[1].endswith(";21.5;40.0"))

    def test_pages_render(self):
        self.assertContains(self.client.get(reverse("dashboard")), "Chaîne du froid")
        sw = self.client.get(reverse("service-worker"))
        self.assertEqual(sw["Content-Type"], "application/javascript")
        manifest = self.client.get(reverse("manifest"))
        self.assertEqual(json.loads(manifest.content)["display"], "standalone")


class MetricsTests(SimpleTestCase):
    def test_dew_point_matches_reference(self):
        self.assertAlmostEqual(dew_point(25, 50), 13.9, delta=0.1)  # Magnus reference value
        self.assertIsNone(dew_point(20, 0))

    def test_mkt_of_constant_series_is_that_temperature(self):
        self.assertEqual(mean_kinetic_temperature([5, 5, 5]), 5.0)

    def test_mkt_weights_heat_spikes_above_average(self):
        self.assertGreater(mean_kinetic_temperature([2, 2, 2, 20]), 6.5)  # arithmetic mean 6.5

    def test_prediction_eta_for_rising_trend(self):
        start = timezone.now()
        points = [(start + timedelta(minutes=m), 20 + 0.1 * m) for m in range(10)]  # +6 °C/h
        prediction = predict_crossing(points, threshold=25)
        self.assertEqual(prediction["slope_per_hour"], 6.0)
        self.assertEqual(prediction["eta_minutes"], 41)  # (25 - 20.9) / 0.1

    def test_no_eta_when_stable_or_not_enough_data(self):
        start = timezone.now()
        stable = [(start + timedelta(minutes=m), 20.0) for m in range(10)]
        self.assertIsNone(predict_crossing(stable, 25)["eta_minutes"])
        self.assertIsNone(predict_crossing(stable[:3], 25))

    def test_episodes_and_time_out_of_range(self):
        start = timezone.now()
        rows = [(start + timedelta(seconds=10 * i), t) for i, t in enumerate([5, 9, 10, 5, 1, 5])]
        found = episodes(rows, lambda t: t < 2 or t > 8)
        self.assertEqual([e["count"] for e in found], [1, 2])  # newest first
        self.assertEqual(time_out_of_range_seconds(rows, lambda t: t < 2 or t > 8), 30)


@override_settings(ALERTS_ASYNC=False, NOTIFICATION_MODE="demo25", ALERT_TEMPERATURE_THRESHOLD=25, ALERT_COOLDOWN_SECONDS=0,
                   ALERT_PREDICTION_MINUTES=15)
class SmartAlertTests(APITestCase):
    def setUp(self):
        cache.clear()
        patcher = patch("DHT.alerts.dispatch")
        self.dispatch = patcher.start()
        self.addCleanup(patcher.stop)

    def add_rising_history(self):
        now = timezone.now()
        for m in range(10, 0, -1):  # 10 min ago -> 1 min ago, +0.3 °C/min
            measure = Dht11.objects.create(temperature=24 - 0.3 * m, humidity=50)
            Dht11.objects.filter(pk=measure.pk).update(date=now - timedelta(minutes=m))

    def post(self, temperature):
        return self.client.post(reverse("dht-create"), {"temperature": temperature, "humidity": 50}, format="json")

    def test_prediction_alert_before_threshold(self):
        self.add_rising_history()
        self.post(24)
        self.dispatch.assert_called_once()
        self.assertIn("Prevision", self.dispatch.call_args.args[0])

    def test_silence_blocks_alerts(self):
        config = AlertSettings.load()
        config.silenced_until = timezone.now() + timedelta(hours=1)
        config.save()
        self.post(30)
        self.dispatch.assert_not_called()

    def test_threshold_change_applies_live(self):
        config = AlertSettings.load()
        config.threshold = 35
        config.save()
        response = self.post(30)
        self.dispatch.assert_not_called()  # the notification rule follows /seuil...
        self.assertTrue(response.data["alert"])  # ...but 30 °C is still outside 2-8 °C

    def test_post_response_has_alert_flag_for_led(self):
        for temperature, alert in [(30, True), (20, True), (8, False), (2, False), (1, True)]:
            self.assertIs(self.post(temperature).data["alert"], alert, temperature)


class DeviceKeyAndListTests(NoNotifications, APITestCase):
    def post(self, **headers):
        return self.client.post(
            reverse("dht-create"), {"temperature": 20, "humidity": 50}, format="json", headers=headers
        )

    def test_no_key_configured_keeps_post_open(self):
        self.assertEqual(self.post().status_code, status.HTTP_201_CREATED)

    @override_settings(DEVICE_API_KEY="s3cret")
    def test_key_required_when_configured(self):
        self.assertEqual(self.post().status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.post(**{"X-Device-Key": "wrong"}).status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.post(**{"X-Device-Key": "s3cret"}).status_code, status.HTTP_201_CREATED)

    @override_settings(DEVICE_API_KEY="s3cret")
    def test_non_ascii_key_is_rejected_not_a_server_error(self):
        self.assertEqual(self.post(**{"X-Device-Key": "clé"}).status_code, status.HTTP_403_FORBIDDEN)

    def test_list_limit(self):
        self.client.force_login(User.objects.create_user("lecteur"))
        for t in range(5):
            Dht11.objects.create(temperature=t, humidity=50)
        self.assertEqual(len(self.client.get(reverse("dht-list")).data["data"]), 5)  # default unchanged
        self.assertEqual(len(self.client.get(reverse("dht-list"), {"limit": 2}).data["data"]), 2)
        self.assertEqual(self.client.get(reverse("dht-list"), {"limit": "x"}).status_code, 400)


@override_settings(ALERT_TEMPERATURE_THRESHOLD=25, ALERT_COOLDOWN_SECONDS=0)
class TelegramCommandTests(TestCase):
    def test_temp_without_data(self):
        self.assertIn("Aucune mesure", telegram_commands.cmd_temp())

    def test_temp_reports_reading_and_state(self):
        Dht11.objects.create(temperature=27.5, humidity=40)
        text = telegram_commands.cmd_temp()
        self.assertIn("27,5 °C", text)
        self.assertIn("Hors plage", text)

    def test_seuil_changes_threshold(self):
        self.assertIn("28,5", telegram_commands.cmd_seuil("28,5"))
        self.assertEqual(AlertSettings.load().threshold, 28.5)
        self.assertIn("invalide", telegram_commands.cmd_seuil("abc"))
        self.assertIn("entre -40 et 80", telegram_commands.cmd_seuil("500"))

    def test_silence_and_resume(self):
        telegram_commands.cmd_silence("30m")
        self.assertTrue(AlertSettings.load().is_silenced)
        telegram_commands.cmd_silence("off")
        self.assertFalse(AlertSettings.load().is_silenced)
        self.assertIn("invalide", telegram_commands.cmd_silence("demain"))

    def test_parse_duration(self):
        self.assertEqual(telegram_commands.parse_duration("1h30"), timedelta(minutes=90))
        self.assertEqual(telegram_commands.parse_duration("45"), timedelta(minutes=45))
        self.assertIsNone(telegram_commands.parse_duration("bientot"))

    def test_lots_and_chart_image(self):
        self.assertIn("Aucun lot", telegram_commands.cmd_lots())
        self.assertIsNone(render_chart_png("1h"))
        Dht11.objects.create(temperature=21, humidity=40)
        self.assertTrue(render_chart_png("1h").startswith(b"\x89PNG"))


class BatchTests(TestCase):
    def make_batch(self, **kwargs):
        defaults = {"name": "Vaccins lot A", "min_temperature": 2, "max_temperature": 8,
                    "start": timezone.now() - timedelta(hours=1)}
        return Batch.objects.create(**{**defaults, **kwargs})

    def add(self, temperature, minutes_ago):
        measure = Dht11.objects.create(temperature=temperature, humidity=50)
        Dht11.objects.filter(pk=measure.pk).update(date=timezone.now() - timedelta(minutes=minutes_ago))

    def test_verdicts(self):
        batch = self.make_batch()
        self.assertEqual(batch_report(batch)["verdict"], "waiting")
        self.add(5, 30)
        self.assertEqual(batch_report(batch)["verdict"], "ok_ongoing")
        self.add(12, 20)
        report = batch_report(batch)
        self.assertEqual(report["verdict"], "broken")
        self.assertEqual(report["excursions"][0]["extreme"], 12)

    def test_measures_outside_tracking_window_are_ignored(self):
        batch = self.make_batch(start=timezone.now() - timedelta(minutes=10))
        self.add(30, 60)  # before the batch started
        self.add(4, 5)
        self.assertEqual(batch_report(batch)["verdict"], "ok_ongoing")

    def test_pages_and_qr(self):
        batch = self.make_batch()
        self.assertEqual(self.client.get(reverse("batch-list")).status_code, 302)  # login required
        self.client.force_login(User.objects.create_user("staff", is_staff=True))
        self.assertContains(self.client.get(reverse("batch-list")), "Vaccins lot A")
        self.client.logout()
        self.assertContains(self.client.get(batch.get_absolute_url()), "Plage autorisée")
        qr = self.client.get(reverse("batch-qr", args=[batch.code]))
        self.assertEqual(qr["Content-Type"], "image/svg+xml")
        self.assertIn(b"<svg", qr.content)
        self.assertEqual(self.client.get(reverse("batch-detail", args=["nope"])).status_code, 404)

    @override_settings(PUBLIC_BASE_URL="http://192.168.11.115:8000")
    def test_qr_uses_public_base_url(self):
        batch = self.make_batch()
        page = self.client.get(batch.get_absolute_url())
        self.assertEqual(page.context["public_url"], f"http://192.168.11.115:8000/lot/{batch.code}/")

    def test_invalid_range_rejected(self):
        with self.assertRaises(ValidationError):
            Batch(name="x", min_temperature=8, max_temperature=2).full_clean()

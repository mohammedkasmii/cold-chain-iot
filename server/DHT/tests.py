import json
from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from .dashboard import MAX_POINTS
from .models import Dht11


class DhtApiTests(APITestCase):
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

    def test_client_cannot_set_date(self):
        self.client.post(
            reverse("dht-create"),
            {"temperature": 20, "humidity": 40, "date": "2000-01-01T00:00:00Z"},
            format="json",
        )
        self.assertNotEqual(Dht11.objects.get().date.year, 2000)

    def test_list_returns_measures_newest_first(self):
        Dht11.objects.create(temperature=20, humidity=40)
        Dht11.objects.create(temperature=21, humidity=41)
        response = self.client.get(reverse("dht-list"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual([m["temperature"] for m in response.data["data"]], [21, 20])

    def test_wrong_methods_return_405(self):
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


@override_settings(**ALL_CHANNELS)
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
        for minutes_ago, temperature in [(50, 20), (40, 26), (35, 28), (30, 22), (10, 27)]:
            self.make(temperature, minutes_ago)
        episodes = self.get_data()["episodes"]
        self.assertEqual(len(episodes), 2)
        self.assertTrue(episodes[0]["ongoing"])  # newest first, still above threshold
        self.assertEqual(episodes[1]["peak"], 28)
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

"""Phase 1: 2-8 °C compliance, incident lifecycle, atomicity and concurrency.

No alert channel is ever contacted: every test here runs with dispatch() replaced.
"""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from . import telegram_commands
from .compliance import HIGH, LOW, NORMAL, classify, is_compliant
from .models import AlertSettings, Dht11, Incident
from .services import enregistrer_mesure
from .testing import FileDatabaseTestCase, NoNotifications


class ComplianceTests(SimpleTestCase):
    def test_boundaries_are_inclusive(self):
        for temperature, expected in [
            (1.9, LOW), (2, NORMAL), (2.1, NORMAL), (5, NORMAL), (7.9, NORMAL), (8, NORMAL), (8.1, HIGH),
            (-40, LOW), (80, HIGH),
        ]:
            self.assertEqual(classify(temperature), expected, temperature)
            self.assertEqual(is_compliant(temperature), expected == NORMAL)


@override_settings(ALERTS_ASYNC=False)
class IncidentLifecycleTests(NoNotifications, APITestCase):
    def post(self, temperature, humidity=50):
        return self.client.post(
            reverse("dht-create"), {"temperature": temperature, "humidity": humidity}, format="json"
        )

    def snapshot(self):
        return list(Incident.objects.order_by("pk").values())

    def test_professor_sequence(self):
        # (reading, incidents, open, min, max, counter) after each reading; values of the newest incident.
        steps = [
            (5, 0, False, None, None, None),
            (9, 1, True, 9, 9, 1),
            (11, 1, True, 9, 11, 2),
            (1, 1, True, 1, 11, 3),
            (6, 1, False, 1, 11, 3),
            (2, 1, False, 1, 11, 3),
            (8, 1, False, 1, 11, 3),
            (9, 2, True, 9, 9, 1),
        ]
        for reading, count, is_open, low, high, counter in steps:
            with self.subTest(reading=reading):
                self.assertEqual(self.post(reading).status_code, 201)
                self.assertEqual(Incident.objects.count(), count)
                if count:
                    last = Incident.objects.order_by("pk").last()
                    self.assertEqual(
                        (last.en_cours, last.temperature_min, last.temperature_max, last.compteur),
                        (is_open, low, high, counter),
                    )

        before = self.snapshot()
        self.assertEqual(self.post(None).status_code, 400)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(Dht11.objects.count(), 8)

        first, second = Incident.objects.order_by("pk")
        self.assertFalse(first.en_cours)
        self.assertEqual((first.temperature_min, first.temperature_max), (1, 11))
        self.assertTrue(second.en_cours)
        self.assertIsNone(second.fin)

    def test_boundaries_create_nothing(self):
        self.post(2)
        self.post(8)
        self.assertFalse(Incident.objects.exists())

    def test_low_excursion_opens_incident(self):
        self.post(1.9)
        incident = Incident.objects.get()
        self.assertEqual((incident.temperature_min, incident.temperature_max), (1.9, 1.9))

    def test_repeated_abnormal_readings_keep_one_incident(self):
        for _ in range(7):
            self.post(9)
        self.assertEqual(Incident.objects.get().compteur, 7)

    def test_timestamps_and_duration_come_from_the_measures(self):
        self.post(9)
        self.post(10)
        self.post(5)
        first, _, last = Dht11.objects.order_by("pk")
        incident = Incident.objects.get()
        self.assertEqual((incident.debut, incident.fin), (first.date, last.date))
        self.assertEqual(incident.duree, last.date - first.date)
        self.assertGreater(incident.duree, timedelta(0))

    def test_normal_interval_sequence_lasts_sixty_minutes(self):
        """TP final §09: 5, 9, 11, 1, 6 °C every 20 minutes gives a 60-minute incident."""
        start = timezone.now()
        for i, temperature in enumerate([5, 9, 11, 1, 6]):
            with patch("django.utils.timezone.now", return_value=start + timedelta(minutes=20 * i)):
                enregistrer_mesure(temperature, 50)
        self.assertEqual(Incident.objects.get().duree, timedelta(minutes=60))

    def test_invalid_requests_change_nothing(self):
        self.post(9)
        before, measures = self.snapshot(), Dht11.objects.count()
        for body in [
            "{bad", "[1]", "", "{}", '{"temperature": 1}', '{"humidity": 50}',
            '{"temperature": null, "humidity": 50}', '{"temperature": "abc", "humidity": 50}',
            '{"temperature": NaN, "humidity": 50}', '{"temperature": "nan", "humidity": 50}',
            '{"temperature": 200, "humidity": 50}', '{"temperature": 5, "humidity": 150}',
            '{"temperature": true, "humidity": 50}', '{"temperature": 5, "humidity": false}',
            '{"temperature": [5], "humidity": 50}',
        ]:
            with self.subTest(body=body):
                response = self.client.post(reverse("dht-create"), body, content_type="application/json")
                self.assertEqual(response.status_code, 400)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(Dht11.objects.count(), measures)

    @override_settings(DEVICE_API_KEY="s3cret")
    def test_rejected_device_key_changes_nothing(self):
        for key in ["wrong", "clé", ""]:
            response = self.client.post(
                reverse("dht-create"), {"temperature": 9, "humidity": 50}, format="json",
                headers={"X-Device-Key": key},
            )
            self.assertEqual(response.status_code, 403, key)
        self.assertFalse(Incident.objects.exists() or Dht11.objects.exists())

    def test_existing_room_temperature_history_is_not_converted(self):
        for temperature in (23, 30, 17):
            Dht11.objects.create(temperature=temperature, humidity=50)
        self.post(5)
        self.assertFalse(Incident.objects.exists())

    def test_incident_failure_rolls_back_the_measure(self):
        self.client.raise_request_exception = False
        self.post(9)
        before = self.snapshot()
        with patch("DHT.services.traiter_mesure", side_effect=RuntimeError("boom")):
            self.assertEqual(self.post(12).status_code, 500)
        self.assertEqual(Dht11.objects.count(), 1)
        self.assertEqual(self.snapshot(), before)

    def test_failure_after_incident_write_rolls_back_both(self):
        """The incident row is really written, then the transaction fails."""
        original = Incident.save

        def save_then_fail(instance, *args, **kwargs):
            original(instance, *args, **kwargs)
            raise RuntimeError("boom")

        with patch.object(Incident, "save", save_then_fail), self.assertRaises(RuntimeError):
            enregistrer_mesure(9, 50)
        self.assertFalse(Incident.objects.exists() or Dht11.objects.exists())

    @override_settings(NOTIFICATION_MODE="demo25")
    def test_notification_failure_keeps_the_stored_measure(self):
        with patch("DHT.alerts.notify_if_too_hot", side_effect=RuntimeError("boom")), self.assertLogs("DHT", "ERROR"):
            self.assertEqual(self.post(30).status_code, 201)
        self.assertEqual((Dht11.objects.count(), Incident.objects.count()), (1, 1))

    @override_settings(NOTIFICATION_MODE="demo25")
    def test_incident_is_independent_of_the_demo_threshold(self):
        config = AlertSettings.load()
        config.threshold = 60
        config.save()
        self.assertTrue(self.post(9).data["alert"])
        self.assertTrue(Incident.objects.get().en_cours)
        self.dispatch.assert_not_called()  # 25 °C rule untouched: 9 °C sends no external message


class ServiceWithoutHttpTests(NoNotifications, TestCase):
    """What a future MQTT subscriber will call."""

    def test_service_stores_and_opens(self):
        measure = enregistrer_mesure(9.5, 60)
        self.assertEqual(Dht11.objects.get(), measure)
        self.assertEqual(Incident.objects.get().debut, measure.date)

    def test_service_rejects_invalid_values_without_side_effect(self):
        enregistrer_mesure(9, 50)
        for temperature, humidity in [
            (None, 50), (float("nan"), 50), ("nan", 50), (float("inf"), 50), (True, 50), ("abc", 50), (200, 50), (9, 150),
            (9, None), (9, float("nan")),
        ]:
            with self.subTest(temperature=temperature, humidity=humidity), self.assertRaises(ValidationError):
                enregistrer_mesure(temperature, humidity)
        self.assertEqual((Dht11.objects.count(), Incident.objects.get().compteur), (1, 1))


class IncidentModelTests(TestCase):
    def test_professor_model_check(self):
        """TP final §02: True False None, then False and a positive duration."""
        now = timezone.now()
        incident = Incident.objects.create(debut=now, temperature_min=9, temperature_max=9)
        self.assertEqual((incident.en_cours, incident.ack1, incident.fin), (True, False, None))
        incident.cloturer(now + timedelta(seconds=5))
        incident.refresh_from_db()
        self.assertFalse(incident.en_cours)
        self.assertEqual(incident.duree, timedelta(seconds=5))

    def test_closing_twice_keeps_the_first_end(self):
        now = timezone.now()
        incident = Incident.objects.create(debut=now, temperature_min=9, temperature_max=9)
        incident.cloturer(now + timedelta(seconds=5))
        incident.cloturer(now + timedelta(seconds=50))
        self.assertEqual(incident.fin, now + timedelta(seconds=5))

    def test_clock_moving_back_never_gives_a_negative_duration(self):
        now = timezone.now()
        incident = Incident.objects.create(debut=now, temperature_min=9, temperature_max=9)
        incident.cloturer(now - timedelta(seconds=5))
        self.assertEqual((incident.fin, incident.duree), (now, timedelta(0)))

    def test_closing_does_not_overwrite_an_acknowledgment(self):
        incident = Incident.objects.create(debut=timezone.now(), temperature_min=9, temperature_max=9)
        Incident.objects.filter(pk=incident.pk).update(ack1=True, message1="Intervention prévue")
        incident.cloturer(timezone.now())  # stale copy in memory
        incident.refresh_from_db()
        self.assertEqual((incident.ack1, incident.message1), (True, "Intervention prévue"))

    def test_database_refuses_a_second_open_incident(self):
        values = {"debut": timezone.now(), "temperature_min": 9, "temperature_max": 9}
        Incident.objects.create(**values)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Incident.objects.create(**values)
        Incident.objects.create(**values, en_cours=False)  # closed ones are unlimited
        self.assertEqual(Incident.objects.count(), 2)

    def test_admin_lists_incidents_read_only(self):
        incident = Incident.objects.create(debut=timezone.now(), temperature_min=9, temperature_max=9)
        self.client.force_login(User.objects.create_superuser("root"))
        self.assertContains(self.client.get(reverse("admin:DHT_incident_changelist")), "9,0")
        self.assertEqual(self.client.get(reverse("admin:DHT_incident_change", args=[incident.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:DHT_incident_add")).status_code, 403)


class ComplianceDisplayTests(NoNotifications, APITestCase):
    """The dashboard, the board and the bot must all follow 2-8 °C."""

    def setUp(self):
        super().setUp()
        self.client.force_login(User.objects.create_user("lecteur"))

    def payload(self):
        return self.client.get(reverse("dashboard-data")).data

    def test_dashboard_payload(self):
        for temperature, expected in [(9.7, "high"), (1, "low"), (8, "normal")]:
            Dht11.objects.create(temperature=temperature, humidity=50)
            data = self.payload()
            self.assertEqual(data["latest"]["compliance"], expected)
            self.assertEqual(data["recent"][0]["compliance"], expected)
        self.assertEqual(data["normal_range"], {"min": 2.0, "max": 8.0})

    def test_payload_never_contains_operator_comments(self):
        enregistrer_mesure(9, 50)
        Incident.objects.update(message1="note interne")
        self.assertNotIn("note interne", self.client.get(reverse("dashboard-data")).content.decode())

    def test_dashboard_forecast_targets_the_upper_limit(self):
        now = timezone.now()
        for minute in range(10, -1, -1):  # 4 °C rising 0.2 °C/min up to 6 °C
            measure = Dht11.objects.create(temperature=6 - 0.2 * minute, humidity=50)
            Dht11.objects.filter(pk=measure.pk).update(date=now - timedelta(minutes=minute))
        self.assertAlmostEqual(self.payload()["prediction"]["eta_minutes"], 10, delta=1)

    def test_telegram_temp(self):
        for temperature, expected in [(9.7, "🔴 Hors plage"), (1, "🔴 Hors plage"), (5, "🟢 Conforme")]:
            Dht11.objects.create(temperature=temperature, humidity=50)
            self.assertIn(expected, telegram_commands.cmd_temp())

    def test_seuil_reply_does_not_claim_to_change_compliance(self):
        self.assertIn("2,0 à 8,0 °C", telegram_commands.cmd_seuil("28"))


class ConcurrentSubmissionTests(FileDatabaseTestCase):
    WORKERS = 8

    def submit(self, temperatures):
        def job(temperature):
            return lambda: Client().post(
                reverse("dht-create"), {"temperature": temperature, "humidity": 50},
                content_type="application/json",
            ).status_code

        return self.together([job(t) for t in temperatures])

    def incidents(self):
        return self.in_thread(lambda: list(Incident.objects.order_by("pk").values()))[0]

    def test_simultaneous_bad_readings_share_one_incident(self):
        temperatures = [9 + i for i in range(self.WORKERS)]
        self.assertEqual(self.submit(temperatures), [201] * self.WORKERS)
        (incident,) = self.incidents()
        self.assertEqual(incident["compteur"], self.WORKERS)  # no lost update
        self.assertEqual((incident["temperature_min"], incident["temperature_max"]), (9, 8 + self.WORKERS))

    def test_mixed_readings_match_a_sequential_replay(self):
        for _ in range(3):
            self.assertEqual(self.submit([9, 5, 1, 6, 12, 7, 10, 3]), [201] * 8)
        measures = self.in_thread(lambda: list(Dht11.objects.order_by("pk").values_list("date", "temperature")))[0]
        self.assertEqual(measures, sorted(measures, key=lambda m: m[0]))  # dates follow storage order
        expected, current = [], None
        for date, temperature in measures:
            if 2 <= temperature <= 8:
                current = None
            elif current is None:
                current = [date, 1]
                expected.append(current)
            else:
                current[1] += 1
        self.assertEqual([[i["debut"], i["compteur"]] for i in self.incidents()], expected)

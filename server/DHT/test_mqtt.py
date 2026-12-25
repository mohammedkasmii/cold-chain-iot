"""Phase 4: MQTT ingestion and LED commands, without any broker (paho is replaced)."""

from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from . import mqtt
from .models import Dht11, Incident
from .testing import NoNotifications, make_operator

TOPIC = "sensors/esp8266-001/dht11"
MQTT_ON = dict(MQTT_HOST="broker.invalid", INGESTION_CHANNEL="mqtt", MQTT_DEVICES=["esp8266-001", "test"])


@override_settings(**MQTT_ON)
class IngestionTests(NoNotifications, TestCase):
    def receive(self, payload='{"temperature": 9.5, "humidity": 40}', topic=TOPIC, retain=False):
        payload = payload.encode() if isinstance(payload, str) else payload
        return mqtt.handle_message(topic, payload, retain)

    def test_measure_goes_through_the_common_service(self):
        with patch("DHT.mqtt.enregistrer_mesure", wraps=mqtt.enregistrer_mesure) as service:
            measure = self.receive()
        service.assert_called_once()
        self.assertEqual((measure.temperature, measure.humidity), (9.5, 40))
        self.assertEqual(Incident.objects.get().compteur, 1)

    def test_professor_simulation_command(self):
        self.assertIsNotNone(self.receive('{"temperature":25.0,"humidity":40}', "sensors/test/dht11"))

    def test_professor_sequence_over_mqtt(self):
        for t in (5, 9, 11, 1, 6, 2, 8, 9, "null"):
            self.receive(f'{{"temperature": {t}, "humidity": 50}}')
        first, second = Incident.objects.order_by("pk")
        self.assertEqual((first.en_cours, first.temperature_min, first.temperature_max), (False, 1, 11))
        self.assertTrue(second.en_cours)
        self.assertEqual(Dht11.objects.count(), 8)

    def test_invalid_messages_are_dropped_without_stopping(self):
        self.receive()
        for payload in ["", "abc", "[1]", "5", "null", '{"temperature": 5}', b"\xff\xfe", "{" * 5000,
                        '{"temperature": "abc", "humidity": 50}', '{"temperature": NaN, "humidity": 50}',
                        '{"temperature": true, "humidity": 50}', '{"temperature": 200, "humidity": 50}',
                        '{"temperature": [5], "humidity": 50}', '{"temperature": {}, "humidity": 50}']:
            with self.subTest(payload=payload[:40]):
                self.assertIsNone(self.receive(payload))
        self.assertEqual((Dht11.objects.count(), Incident.objects.get().compteur), (1, 1))

    def test_unknown_device_and_topic_are_ignored(self):
        for topic in ("sensors/pirate/dht11", "sensors/esp8266-001/other", "x"):
            self.assertIsNone(self.receive(topic=topic))
        self.assertFalse(Dht11.objects.exists())

    def test_retained_message_is_ignored(self):
        """The broker replays it at each reconnection: storing it would duplicate an old measure."""
        self.assertIsNone(self.receive(retain=True))
        self.assertFalse(Dht11.objects.exists())

    @override_settings(MQTT_HOST="", INGESTION_CHANNEL="http")
    def test_only_the_active_channel_stores(self):
        self.assertIsNone(self.receive())
        self.assertFalse(Dht11.objects.exists())

    def test_http_is_refused_while_mqtt_is_active(self):
        response = self.client.post(
            reverse("dht-create"), {"temperature": 5, "humidity": 50}, content_type="application/json")
        self.assertEqual(response.status_code, 409)
        self.assertFalse(Dht11.objects.exists())

    def test_database_error_is_logged_not_raised(self):
        with patch("DHT.mqtt.enregistrer_mesure", side_effect=RuntimeError("boom")), self.assertLogs("DHT", "ERROR"):
            self.assertIsNone(self.receive())

    def test_board_receives_the_same_verdict_as_over_http(self):
        self.assertEqual(mqtt.status_message(self.receive()), "ALERT")
        self.assertEqual(mqtt.status_message(self.receive('{"temperature": 8, "humidity": 40}')), "OK")


@override_settings(**MQTT_ON, MQTT_DEVICE_ID="esp8266-001")
class LedCommandTests(TestCase):
    def setUp(self):
        self.operator = make_operator("TECH")
        self.client.force_login(self.operator.user)
        patcher = patch("DHT.views.publish_led")
        self.publish = patcher.start()
        self.addCleanup(patcher.stop)

    def send(self, state):
        return self.client.post(reverse("led-command"), {"state": state}, follow=True)

    def test_three_commands(self):
        for state in ("ON", "OFF", "AUTO"):
            self.assertContains(self.send(state), state)
            self.publish.assert_called_with(state)

    def test_anything_else_is_refused(self):
        for state in ("", "on", "BLINK", "ON\nOFF"):
            self.assertEqual(self.send(state).status_code, 400)
        self.publish.assert_not_called()

    def test_broker_down_is_explained(self):
        self.publish.side_effect = OSError("refused")
        self.assertContains(self.send("ON"), "Commande non envoyée")

    def test_access(self):
        self.assertEqual(self.client.get(reverse("led-command")).status_code, 405)
        self.client.force_login(User.objects.create_user("lecteur"))
        self.assertEqual(self.send("ON").status_code, 403)
        self.assertNotContains(self.client.get(reverse("dashboard")), reverse("led-command"))
        self.client.logout()
        self.assertEqual(self.client.post(reverse("led-command"), {"state": "ON"}).status_code, 302)
        self.publish.assert_not_called()

    @override_settings(MQTT_HOST="")
    def test_hidden_and_404_without_mqtt(self):
        self.assertNotContains(self.client.get(reverse("dashboard")), reverse("led-command"))
        self.assertEqual(self.send("ON").status_code, 404)

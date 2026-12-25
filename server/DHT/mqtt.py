"""MQTT channel: measures in, LED commands and thermal status out.

Topics (from the MQTT TP):
    sensors/<device>/dht11        board -> server   {"temperature": 5.0, "humidity": 60.0}
    devices/<device>/cmd/led      server -> board   ON, OFF or AUTO
    devices/<device>/status       server -> board   ALERT or OK, the "alert" flag of POST /post/

Measures go through services.enregistrer_mesure(), exactly like HTTP. Only one channel stores at a
time (INGESTION_CHANNEL), so running both to compare them never records a measure twice.
"""

import json
import logging

import paho.mqtt.client as mqtt
from django.conf import settings
from django.core.exceptions import ValidationError

from .alerts import notifier_mesure
from .compliance import is_compliant
from .services import enregistrer_mesure

logger = logging.getLogger(__name__)

SENSOR_TOPIC = "sensors/+/dht11"
LED_STATES = ("ON", "OFF", "AUTO")
MAX_PAYLOAD = 512  # bytes; a real message is about 40
CONNECT_TIMEOUT = 3  # seconds, for a command sent from a web page


def new_client(client_id=""):
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    if settings.MQTT_USERNAME:
        client.username_pw_set(settings.MQTT_USERNAME, settings.MQTT_PASSWORD)
    if settings.MQTT_TLS:
        client.tls_set()
    return client


def handle_message(topic, payload, retain=False):
    """Store one received measure. Returns it, or None when the message is ignored. Never raises."""
    parts = topic.split("/")
    if len(parts) != 3 or parts[0] != "sensors" or parts[2] != "dht11" or parts[1] not in settings.MQTT_DEVICES:
        logger.warning("MQTT: ignored topic %.100r", topic)
        return None
    if retain:  # an old measure replayed by the broker at each connection
        logger.info("MQTT: ignored retained message")
        return None
    if settings.INGESTION_CHANNEL != "mqtt":
        logger.info("MQTT: received but not stored (INGESTION_CHANNEL=%s)", settings.INGESTION_CHANNEL)
        return None
    try:
        if len(payload) > MAX_PAYLOAD:
            raise ValueError("payload too long")
        data = json.loads(payload)
        measure = enregistrer_mesure(data["temperature"], data["humidity"])
    except (ValueError, KeyError, TypeError, ValidationError) as error:
        logger.warning("MQTT: invalid message ignored (%s)", type(error).__name__)
        return None
    except Exception:
        logger.exception("MQTT: measure not stored")
        return None
    notifier_mesure(measure)
    return measure


def status_message(measure):
    return "OK" if is_compliant(measure.temperature) else "ALERT"


def publish_led(state):
    """Send one LED command. Raises OSError or TimeoutError when the broker does not confirm it.

    Not retained: a board that reconnects later must not replay an old command.
    """
    client = new_client()
    client.connect_timeout = CONNECT_TIMEOUT
    client.connect(settings.MQTT_HOST, settings.MQTT_PORT)
    client.loop_start()
    try:
        info = client.publish(f"devices/{settings.MQTT_DEVICE_ID}/cmd/led", state, qos=1)
        info.wait_for_publish(CONNECT_TIMEOUT)
        if not info.is_published():
            raise TimeoutError("not confirmed by the broker")
    finally:
        client.disconnect()
        client.loop_stop()

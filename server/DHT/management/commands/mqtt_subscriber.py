"""python manage.py mqtt_subscriber — receives the board's measures through the MQTT broker.

Run one instance. It reconnects by itself when the broker or the network comes back.
"""

import logging

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from DHT.mqtt import SENSOR_TOPIC, handle_message, new_client, status_message

logger = logging.getLogger("DHT.mqtt")


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code.is_failure:
        logger.error("MQTT: connexion refusée (%s)", reason_code)
        return
    client.subscribe(SENSOR_TOPIC, qos=1)
    logger.info("MQTT connecté, abonné à %s", SENSOR_TOPIC)


def on_disconnect(client, userdata, flags, reason_code, properties):
    logger.warning("MQTT déconnecté (%s), reconnexion automatique", reason_code)


def on_message(client, userdata, message):
    close_old_connections()  # long-running process: drop a dead database connection
    measure = handle_message(message.topic, message.payload, message.retain)
    if measure is not None:
        logger.info("Mesure %s enregistrée : %s °C, %s %%", measure.pk, measure.temperature, measure.humidity)
        device = message.topic.split("/")[1]
        client.publish(f"devices/{device}/status", status_message(measure))


class Command(BaseCommand):
    help = "Reçoit les mesures du capteur par MQTT."

    def handle(self, *args, **options):
        if not settings.MQTT_HOST:
            raise CommandError("MQTT_HOST est vide : renseignez-le dans server/.env.")
        if settings.INGESTION_CHANNEL != "mqtt":
            self.stdout.write("INGESTION_CHANNEL n'est pas « mqtt » : les messages seront affichés, pas enregistrés.")
        # Fixed id: if a second subscriber starts, the broker disconnects the first one.
        client = new_client("django-dht")
        client.on_connect = on_connect
        client.on_disconnect = on_disconnect
        client.on_message = on_message
        client.reconnect_delay_set(1, 30)
        client.connect_async(settings.MQTT_HOST, settings.MQTT_PORT, keepalive=60)
        try:
            client.loop_forever(retry_first_connection=True)
        except KeyboardInterrupt:
            client.disconnect()
            self.stdout.write("Arrêt.")

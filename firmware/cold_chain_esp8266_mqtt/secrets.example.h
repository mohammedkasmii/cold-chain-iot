// Copy this file to secrets.h (same folder) and fill in your values.
// secrets.h is git-ignored — never commit real credentials.
#pragma once

#define WIFI_SSID "NOM_DU_WIFI"        // must be a 2.4 GHz network
#define WIFI_PASSWORD "MOT_DE_PASSE"
// Real IPv4 of the PC running Mosquitto (ipconfig) — never 127.0.0.1 or localhost.
#define MQTT_SERVER "192.168.1.20"
#define MQTT_PORT 1883
#define DEVICE_ID "esp8266-001"
// Only when the broker uses passwords (mqtt/mosquitto.conf).
// #define MQTT_USERNAME "esp8266-001"
// #define MQTT_PASSWORD "change-me"

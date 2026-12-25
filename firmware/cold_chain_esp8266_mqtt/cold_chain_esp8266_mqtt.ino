// Cold Chain — ESP8266 NodeMCU + DHT11, MQTT variant (the HTTP firmware stays in cold_chain_esp8266).
// Publishes measures on sensors/<id>/dht11 and obeys devices/<id>/cmd/led.
// Wiring: DHT11 VCC -> 3V3, GND -> GND, DATA -> D2 (GPIO4). Library: PubSubClient.
//
// Onboard LED, automatic mode: off = all good, fast blink = outside 2-8 °C, slow blink = Wi-Fi,
// broker or server problem. ON / OFF replace it for 60 s, then automatic mode returns. AUTO returns
// at once. During a command the LED blips every 2 s: "off" must never look like "all good".

#include <ESP8266WiFi.h>
#include <PubSubClient.h>
#include <DHT.h>

#include "secrets.h"  // copy secrets.example.h

#ifndef MQTT_USERNAME
#define MQTT_USERNAME nullptr
#define MQTT_PASSWORD nullptr
#endif

#define DHTPIN D2
#define DHTTYPE DHT11
#define LED_PIN LED_BUILTIN  // GPIO2, active LOW

const char* TOPIC_MEASURE = "sensors/" DEVICE_ID "/dht11";
const char* TOPIC_LED = "devices/" DEVICE_ID "/cmd/led";
const char* TOPIC_STATUS = "devices/" DEVICE_ID "/status";

const unsigned long SEND_INTERVAL_MS = 10000;   // one measure every 10 s
const unsigned long RETRY_MS = 5000;            // between two connection attempts
const unsigned long STATUS_TIMEOUT_MS = 35000;  // no server answer for 3 measures = problem
const unsigned long MANUAL_MS = 60000;          // duration of a remote LED command
const unsigned long MANUAL_PERIOD_MS = 2000;    // signature of a remote command: one short blip...
const unsigned long MANUAL_BLIP_MS = 100;       // ...of the opposite state in each period
const unsigned long BLINK_ALERT_MS = 200;
const unsigned long BLINK_PROBLEM_MS = 1000;

enum LedCommand { LED_AUTO, LED_FORCED_ON, LED_FORCED_OFF };

WiFiClient network;
PubSubClient mqtt(network);
DHT dht(DHTPIN, DHTTYPE);

LedCommand command = LED_AUTO;
unsigned long commandMs = 0;
bool thermalAlert = false;
bool statusReceived = false;
unsigned long statusMs = 0;
unsigned long lastSendMs = 0;
unsigned long lastTryMs = 0;

void updateLed() {
  if (command != LED_AUTO && millis() - commandMs >= MANUAL_MS) {
    command = LED_AUTO;
    Serial.println("LED : retour au mode automatique");
  }
  bool on = false;
  if (command != LED_AUTO) {
    bool blip = (millis() - commandMs) % MANUAL_PERIOD_MS >= MANUAL_PERIOD_MS - MANUAL_BLIP_MS;
    on = (command == LED_FORCED_ON) != blip;
  } else {
    bool problem = !mqtt.connected() || !statusReceived || millis() - statusMs > STATUS_TIMEOUT_MS;
    if (problem) on = (millis() / BLINK_PROBLEM_MS) % 2;
    else if (thermalAlert) on = (millis() / BLINK_ALERT_MS) % 2;
  }
  digitalWrite(LED_PIN, on ? LOW : HIGH);
}

void onMessage(char* topic, byte* payload, unsigned int length) {
  String text;
  for (unsigned int i = 0; i < length && i < 16; i++) text += (char)payload[i];
  Serial.printf("MQTT recu : %s = %s\n", topic, text.c_str());

  if (strcmp(topic, TOPIC_STATUS) == 0) {
    // The server applies the 2-8 °C rule, as in the HTTP answer.
    if (text != "ALERT" && text != "OK") return;
    thermalAlert = text == "ALERT";
    statusReceived = true;
    statusMs = millis();
  } else if (strcmp(topic, TOPIC_LED) == 0) {
    if (text == "ON") command = LED_FORCED_ON;
    else if (text == "OFF") command = LED_FORCED_OFF;
    else if (text == "AUTO") command = LED_AUTO;
    else { Serial.println("Commande LED inconnue (ON, OFF ou AUTO)"); return; }
    commandMs = millis();
  }
}

// One attempt every 5 s, so that the LED and the sensor keep working meanwhile.
void keepConnected() {
  if (mqtt.connected() || (lastTryMs != 0 && millis() - lastTryMs < RETRY_MS)) return;
  lastTryMs = millis();
  if (WiFi.status() != WL_CONNECTED) {  // the ESP8266 reconnects by itself after WiFi.begin
    Serial.println("Wi-Fi non connecte (SSID/mot de passe ? reseau 2,4 GHz ?)");
    return;
  }
  Serial.print("Connexion MQTT... ");
  if (mqtt.connect(DEVICE_ID, MQTT_USERNAME, MQTT_PASSWORD)) {
    mqtt.subscribe(TOPIC_LED, 1);
    mqtt.subscribe(TOPIC_STATUS);
    Serial.println("OK");
  } else {
    Serial.printf("echec, code %d\n", mqtt.state());
  }
}

void sendMeasure() {
  float temperature = dht.readTemperature();
  float humidity = dht.readHumidity();
  if (isnan(temperature) || isnan(humidity)) {
    Serial.println("Erreur lecture DHT11");
    return;
  }
  // Keys must match the Django service exactly.
  String json = "{\"temperature\":" + String(temperature, 1) + ",\"humidity\":" + String(humidity, 1) + "}";
  bool sent = mqtt.publish(TOPIC_MEASURE, json.c_str());
  Serial.println((sent ? "Publie : " : "Echec publication : ") + json);
}

void setup() {
  Serial.begin(115200);
  delay(100);
  Serial.println("\n--- Cold Chain ESP8266 (MQTT) ---");
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, HIGH);  // off
  dht.begin();
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  mqtt.setServer(MQTT_SERVER, MQTT_PORT);
  mqtt.setSocketTimeout(3);  // seconds
  mqtt.setCallback(onMessage);
}

void loop() {
  keepConnected();
  mqtt.loop();
  updateLed();
  if (mqtt.connected() && (lastSendMs == 0 || millis() - lastSendMs >= SEND_INTERVAL_MS)) {
    lastSendMs = millis();
    sendMeasure();
  }
}

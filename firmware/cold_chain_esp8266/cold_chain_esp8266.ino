// Cold Chain — ESP8266 NodeMCU + DHT11
// Reads temperature/humidity and POSTs them as JSON to the Django API.
// Wiring: DHT11 VCC -> 3V3, GND -> GND, DATA -> D2 (GPIO4).

#include <ESP8266WiFi.h>
#include <ESP8266HTTPClient.h>
#include <WiFiClient.h>
#include <DHT.h>

#include "secrets.h"  // WIFI_SSID, WIFI_PASSWORD, SERVER_URL (copy secrets.example.h)

#define DHTPIN D2
#define DHTTYPE DHT11

const unsigned long SEND_INTERVAL_MS = 10000;  // one measure every 10 s
const unsigned long WIFI_TIMEOUT_MS = 20000;
const uint16_t HTTP_TIMEOUT_MS = 5000;

DHT dht(DHTPIN, DHTTYPE);
unsigned long lastSendMs = 0;

bool connectWiFi() {
  if (WiFi.status() == WL_CONNECTED) return true;

  Serial.print("Connexion Wi-Fi a ");
  Serial.print(WIFI_SSID);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < WIFI_TIMEOUT_MS) {
    delay(500);
    Serial.print(".");
  }

  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("\nEchec Wi-Fi (SSID/mot de passe ? reseau 2,4 GHz ?)");
    return false;
  }
  Serial.print("\nWi-Fi connecte, IP : ");
  Serial.println(WiFi.localIP());
  return true;
}

void sendMeasure(float temperature, float humidity) {
  // Keys must match the Django serializer fields exactly.
  String json = "{\"temperature\":" + String(temperature, 1) +
                ",\"humidity\":" + String(humidity, 1) + "}";
  Serial.println("JSON envoye : " + json);

  WiFiClient client;
  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT_MS);
  http.begin(client, SERVER_URL);
  http.addHeader("Content-Type", "application/json");

  int httpCode = http.POST(json);
  Serial.print("Code HTTP : ");
  Serial.println(httpCode);
  if (httpCode > 0) {
    Serial.println("Reponse : " + http.getString());
  } else {
    Serial.println("Erreur connexion : " + http.errorToString(httpCode));
  }
  http.end();
}

void setup() {
  Serial.begin(115200);
  delay(100);
  Serial.println("\n--- Cold Chain ESP8266 ---");
  dht.begin();
  WiFi.mode(WIFI_STA);
  connectWiFi();
}

void loop() {
  if (millis() - lastSendMs < SEND_INTERVAL_MS && lastSendMs != 0) return;
  lastSendMs = millis();

  float temperature = dht.readTemperature();
  float humidity = dht.readHumidity();
  if (isnan(temperature) || isnan(humidity)) {
    Serial.println("Erreur lecture DHT11");
    return;
  }
  Serial.printf("Temperature = %.1f C  Humidite = %.1f %%\n", temperature, humidity);

  if (connectWiFi()) {
    sendMeasure(temperature, humidity);
  }
}

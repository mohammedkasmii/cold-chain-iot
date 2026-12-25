// Cold Chain — ESP8266 NodeMCU + DHT11
// Reads temperature/humidity and POSTs them as JSON to the Django API.
// Wiring: DHT11 VCC -> 3V3, GND -> GND, DATA -> D2 (GPIO4).
// Onboard LED: off = all good, fast blink = temperature alert, slow blink = Wi-Fi/server problem.

#include <ESP8266WiFi.h>
#include <ESP8266HTTPClient.h>
#include <WiFiClient.h>
#include <WiFiClientSecure.h>
#include <time.h>
#include <DHT.h>

#include "secrets.h"  // WIFI_SSID, WIFI_PASSWORD, SERVER_URL [, DEVICE_API_KEY, USE_HTTPS] (copy secrets.example.h)

#ifndef DEVICE_API_KEY
#define DEVICE_API_KEY ""  // optional: must match DEVICE_API_KEY in server/.env when set there
#endif

#define DHTPIN D2
#define DHTTYPE DHT11
#define LED_PIN LED_BUILTIN  // GPIO2, active LOW

const unsigned long SEND_INTERVAL_MS = 10000;  // one measure every 10 s
const unsigned long WIFI_TIMEOUT_MS = 20000;
const uint16_t HTTP_TIMEOUT_MS = 5000;
const unsigned long BLINK_ALERT_MS = 200;
const unsigned long BLINK_PROBLEM_MS = 1000;

enum LedMode { LED_IDLE, LED_ALERT, LED_PROBLEM };

#ifdef USE_HTTPS  // HTTPS: the server is accepted only with a certificate signed by this authority
const BearSSL::X509List rootCa(SERVER_ROOT_CA);
#endif

DHT dht(DHTPIN, DHTTYPE);
unsigned long lastSendMs = 0;
LedMode ledMode = LED_IDLE;

void updateLed() {
  bool on = false;
  if (ledMode == LED_ALERT) on = (millis() / BLINK_ALERT_MS) % 2;
  if (ledMode == LED_PROBLEM) on = (millis() / BLINK_PROBLEM_MS) % 2;
  digitalWrite(LED_PIN, on ? LOW : HIGH);
}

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

// Returns the LED mode to show after this send.
LedMode sendMeasure(float temperature, float humidity) {
  // Keys must match the Django serializer fields exactly.
  String json = "{\"temperature\":" + String(temperature, 1) +
                ",\"humidity\":" + String(humidity, 1) + "}";
  Serial.println("JSON envoye : " + json);

#ifdef USE_HTTPS
  if (time(nullptr) < 1700000000) {  // certificates have dates: wait for the clock (NTP, see setup)
    Serial.println("Heure pas encore recue (NTP), mesure non envoyee");
    return LED_PROBLEM;
  }
  WiFiClientSecure client;
  client.setTrustAnchors(&rootCa);
#else
  WiFiClient client;
#endif
  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT_MS);
  http.begin(client, SERVER_URL);
  http.addHeader("Content-Type", "application/json");
  if (strlen(DEVICE_API_KEY) > 0) http.addHeader("X-Device-Key", DEVICE_API_KEY);

  int httpCode = http.POST(json);
  Serial.print("Code HTTP : ");
  Serial.println(httpCode);

  LedMode mode = LED_PROBLEM;
  if (httpCode > 0) {
    String body = http.getString();
    Serial.println("Reponse : " + body);
    if (httpCode == HTTP_CODE_CREATED) {
      // The server adds "alert":true when the temperature is outside 2-8 °C.
      mode = body.indexOf("\"alert\":true") >= 0 ? LED_ALERT : LED_IDLE;
    }
  } else {
    Serial.println("Erreur connexion : " + http.errorToString(httpCode));
  }
  http.end();
  return mode;
}

void setup() {
  Serial.begin(115200);
  delay(100);
  Serial.println("\n--- Cold Chain ESP8266 ---");
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, HIGH);  // off
  dht.begin();
  WiFi.mode(WIFI_STA);
#ifdef USE_HTTPS
  configTime(0, 0, "pool.ntp.org");
#endif
  connectWiFi();
}

void loop() {
  updateLed();
  if (millis() - lastSendMs < SEND_INTERVAL_MS && lastSendMs != 0) return;
  lastSendMs = millis();

  float temperature = dht.readTemperature();
  float humidity = dht.readHumidity();
  if (isnan(temperature) || isnan(humidity)) {
    Serial.println("Erreur lecture DHT11");
    return;
  }
  Serial.printf("Temperature = %.1f C  Humidite = %.1f %%\n", temperature, humidity);

  ledMode = connectWiFi() ? sendMeasure(temperature, humidity) : LED_PROBLEM;
}

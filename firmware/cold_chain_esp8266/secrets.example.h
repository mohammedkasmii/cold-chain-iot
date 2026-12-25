// Copy this file to secrets.h (same folder) and fill in your values.
// secrets.h is git-ignored — never commit real credentials.
#pragma once

#define WIFI_SSID "NOM_DU_WIFI"        // must be a 2.4 GHz network
#define WIFI_PASSWORD "MOT_DE_PASSE"
// Real IPv4 of the PC running Django (ipconfig) — never 127.0.0.1 or localhost.
#define SERVER_URL "http://192.168.1.20:8000/post/"
// Optional: only if DEVICE_API_KEY is set in server/.env (same value on both sides).
// #define DEVICE_API_KEY "change-me"

// Deployed server: use its https:// address in SERVER_URL and paste the root certificate (public) of
// its authority here. Without these lines the board only speaks plain HTTP, for the local network.
// #define USE_HTTPS
// const char SERVER_ROOT_CA[] = R"EOF(
// -----BEGIN CERTIFICATE-----
// ...
// -----END CERTIFICATE-----
// )EOF";

# Cold Chain — ESP8266 + DHT11 → Django REST API

Monitors a refrigerator between 2 and 8 °C: measures, incidents with operator acknowledgment, archive and a 15-minute AI forecast.

**Online: <https://mohammedkasmiii.pythonanywhere.com>** (login required). The measures of the acceptance tests there are simulated.

## Architecture

```mermaid
flowchart LR
    DHT[DHT11 sensor] --> ESP[ESP8266]
    ESP -- "HTTP(S) POST /post/ + device key" --> API[Django REST API]
    ESP -- MQTT --> MQ[Mosquitto] --> SUB[mqtt_subscriber]
    API --> SVC[services.py<br>one transaction per measure]
    SUB --> SVC
    SVC --> DB[(SQLite)]
    SVC --> ALERT[Notifications<br>Gmail, Telegram, ntfy]
    DB --> WEB[Dashboard, incidents,<br>archive, CSV export]
    DB --> ML[AI forecast<br>scikit-learn] --> WEB
```

HTTP and MQTT share the same service, and only one of them stores measures at a time (`INGESTION_CHANNEL`).

## Layout

```
IOT Project/
├── server/                     # Django project
│   ├── projet/                 # settings, root urls
│   ├── DHT/                    # app: models, serializers, api, urls, admin, tests
│   ├── .env.example            # copy to .env
│   ├── pyproject.toml / uv.lock
│   └── requirements.txt        # same deps for pip users
├── firmware/
│   ├── cold_chain_esp8266/     # HTTP sketch (+ secrets.example.h)
│   └── cold_chain_esp8266_mqtt/ # MQTT sketch, with remote LED
├── mqtt/                       # Mosquitto configuration and instructions
├── ml/                         # ML tutorial notebook and training script
├── livrables/                  # documents to hand in and present
├── DEPLOYMENT.md               # going online: settings, hosting, backups
└── resources/                  # professor's handouts (local only, git-ignored: contain lab Wi-Fi credentials)
```

## Setup

Python 3.13 or 3.14, and [uv](https://docs.astral.sh/uv/) or pip. Then flash the board: see [Firmware](#firmware). To go online: [DEPLOYMENT.md](DEPLOYMENT.md).

```powershell
cd server
copy .env.example .env          # then set DJANGO_SECRET_KEY
uv sync                         # or: python -m venv .venv; .venv\Scripts\activate; pip install -r requirements.txt
uv run python manage.py migrate
uv run python manage.py createsuperuser
uv run python manage.py runserver 0.0.0.0:8000
uv run python manage.py test DHT
```

| Method | URL | Purpose |
|---|---|---|
| POST | `http://<PC_IP>:8000/post/` | Store a measure `{"temperature": 24.5, "humidity": 54.0}` → **201** |
| GET | `http://<PC_IP>:8000/list/` | Login required. All measures, newest first: `{"data": [...]}` (optional `?limit=N`, max 1000) |
| — | `http://127.0.0.1:8000/admin/` | Django admin |
| GET | `http://<PC_IP>:8000/dashboard-data/?period=1h\|24h\|7d` | Dashboard data: latest, stats, downsampled series, alert episodes |
| GET | `http://<PC_IP>:8000/export.csv?period=…` | Measures of the period as CSV (Excel-friendly) |

Everything except `/post/`, the login page and a batch's own page needs a login.

## Accounts and roles

| Role | Asked to react when the counter is |
|---|---|
| Technicien | above 0 |
| Manager | above 3 |
| Direction | above 6 |

Create the users in the admin and give each one an *Operateur* profile, or run `uv run python manage.py create_demo_operators` for three demo accounts (random passwords, shown once). Operators acknowledge an incident from **Incidents**, with an optional comment. Ten wrong passwords block a user name for 15 minutes.

## Dashboard

Open `http://<PC_IP>:8000/` (PC or phone on the same Wi-Fi). Live status with thermometer, sensor online badge, 1 h / 24 h / 7 j charts with the 2-8 °C range, min/avg/max, out-of-range episodes, latest measures, CSV export, light/dark theme.

Installable as an app (PWA): on the PC open `http://localhost:8000/` in Chrome/Edge → *Install*. Browsers only allow installation on `localhost` or HTTPS, so on a phone over the LAN IP use *Add to home screen* (shortcut) or serve it over HTTPS.

## Smart features (v0.2)

| Feature | How to use it |
|---|---|
| AI forecast | Automatic, needs 15 min of measures in the refrigerator range (3.3-11.8 °C, 56-85 % humidity); otherwise "indisponible". Experimental: it misses most crossings and never opens an incident. |
| Trend | Automatic. Dashboard shows the trend (°C/h) and "Limite atteinte dans ~X min" (8 °C); in `demo25` mode, an early notification is sent when the 25 °C notification threshold is predicted within `ALERT_PREDICTION_MINUTES` (default 15). |
| Telegram bot | In a second terminal: `uv run python manage.py telegram_bot`. Commands: `/temp`, `/graphe 24h`, `/seuil 28`, `/silence 30m` (`/silence off`), `/lots`. Only the chat in `TELEGRAM_CHAT_ID` is answered. |
| Batches + QR | Dashboard → **Lots** → *Nouveau lot* (admin form: name, product, min/max °C, start/end). Each batch page shows its verdict, time out of range, excursions and a QR code; *Imprimer l'étiquette* prints a label. Set `PUBLIC_BASE_URL=http://<PC_IP>:8000` so the QR opens on a phone. |
| Board LED | Built-in NodeMCU LED: off = OK, fast blink = temperature outside 2-8 °C, slow blink = Wi-Fi/server problem. |
| Dew point, MKT | Dashboard readings and period stats; MKT also on batch pages. |
| Device key (optional) | Set `DEVICE_API_KEY` in `server/.env` and the same `#define DEVICE_API_KEY` in `secrets.h`; `/post/` then rejects requests without `X-Device-Key` (403). |

The notification threshold and cooldown start from `.env`, then live in the database: change them with `/seuil` or in the admin (*Alert settings*).

## Compliance and incidents (2-8 °C)

- Normal range: 2 °C to 8 °C, limits included (`DHT/compliance.py`, the only place that decides it).
- `DHT/services.py` → `enregistrer_mesure(temperature, humidity)` stores a measure and opens, updates or closes the incident in one transaction. `POST /post/` uses it; any other source must call it too.
- A measure added by hand in the admin does not touch incidents. Old measures are never converted into incidents.
- Incidents are visible in **Incidents** and in the admin (read-only). Only a new compliant measure closes one, never a silent sensor.

## MQTT

See [mqtt/README.md](mqtt/README.md). `INGESTION_CHANNEL` chooses the only channel that stores measures.

## Notifications

`NOTIFICATION_MODE=incident` (default) announces each incident at its opening, at each escalation and at its closure. `NOTIFICATION_MODE=demo25` applies the alerts TP instead: temperature above 25 °C. Neither changes compliance.

`DHT/alerts.py` is called after each stored measure, over HTTP or MQTT. Each channel turns on when its values are set in `server/.env`, and channels are independent (one failing does not block the others).

| Channel | Setup | `.env` keys |
|---|---|---|
| Gmail | 2-step verification → app password | `GMAIL_USER`, `GMAIL_APP_PASSWORD`, `ALERT_EMAIL_RECIPIENTS` |
| Telegram message | @BotFather `/newbot` → token; send `/start` to the bot; chat id from `https://api.telegram.org/bot<TOKEN>/getUpdates` | `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID` |
| ntfy push | Install the ntfy app → subscribe to the topic | `NTFY_TOPIC` |
| Telegram voice call | Send `/start` to @CallMeBot_txtbot; allow calls in Telegram privacy settings | `CALLMEBOT_TELEGRAM_USER` (`@username`) |

`ALERT_TEMPERATURE_THRESHOLD` (default 25) and `ALERT_COOLDOWN_SECONDS` (0 = alert on every reading, as in the TP table; 300 avoids spam). Restart the server after editing `.env`.

## Firmware

1. Wiring: DHT11 VCC → 3V3, GND → GND, DATA → D2.
2. Arduino IDE: board **NodeMCU 1.0 (ESP-12E)**, libraries *DHT sensor library* + *Adafruit Unified Sensor*.
3. Copy `secrets.example.h` → `secrets.h`; set Wi-Fi (2.4 GHz) and `SERVER_URL` with the PC's IPv4 from `ipconfig`.
4. Upload, open Serial Monitor at **115200** baud, expect `Code HTTP : 201`.

PC and board must be on the same Wi-Fi, and port 8000 allowed in Windows Firewall (private network).

> `.env.example` is a lab setup (`DEBUG=True`, `ALLOWED_HOSTS=*`, no device key). Before going online, follow [DEPLOYMENT.md](DEPLOYMENT.md), starting with the administrator password.

## Known limitations

- **Hardware:** the board was tested over HTTP on the local network. HTTPS to the online site is built but not yet tested on the board; MQTT was tested with a real broker and a simulated board.
- **Lost measures:** the board keeps nothing in memory. Measures taken while the server cannot be reached are lost; short connection failures were seen with the free hosting.
- **Free hosting:** one web process, a site to extend regularly, no permanent task. The Telegram bot and the MQTT subscriber therefore run locally only.
- **Notifications:** off online. Real Gmail and Telegram delivery is not yet proven.
- **AI forecast:** experimental. It misses most crossings, needs 15 minutes without a missing minute, and never opens or closes an incident.
- **Sensor:** a DHT11 is accurate to about ±2 °C, which is wide for a 2-8 °C range. This is a student project, not a certified medical device.

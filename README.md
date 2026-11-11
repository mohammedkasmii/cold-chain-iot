# Cold Chain — ESP8266 + DHT11 → Django REST API

```
DHT11 → ESP8266 → Wi-Fi → HTTP POST (JSON) → Django REST API → SQLite → GET /list/
```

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
│   └── cold_chain_esp8266/     # Arduino sketch (+ secrets.example.h)
└── resources/                  # professor's handouts (local only, git-ignored: contain lab Wi-Fi credentials)
```

## Server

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
| GET | `http://<PC_IP>:8000/list/` | All measures, newest first: `{"data": [...]}` |
| — | `http://127.0.0.1:8000/admin/` | Django admin |
| GET | `http://<PC_IP>:8000/dashboard-data/?period=1h\|24h\|7d` | Dashboard data: latest, stats, downsampled series, alert episodes |
| GET | `http://<PC_IP>:8000/export.csv?period=…` | Measures of the period as CSV (Excel-friendly) |

## Dashboard

Open `http://<PC_IP>:8000/` (PC or phone on the same Wi-Fi). Live status with thermometer, sensor online badge, 1 h / 24 h / 7 j charts with the threshold line, min/avg/max, threshold-exceeded episodes, latest measures, CSV export, light/dark theme.

Installable as an app (PWA): on the PC open `http://localhost:8000/` in Chrome/Edge → *Install*. Browsers only allow installation on `localhost` or HTTPS, so on a phone over the LAN IP use *Add to home screen* (shortcut) or serve it over HTTPS.

## Alerts (temperature > threshold)

`DHT/alerts.py` is called from `Dhtviews.perform_create()`. Each channel turns on when its values are set in `server/.env`, and channels are independent (one failing does not block the others).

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

> Lab setup only: `ALLOWED_HOSTS=*`, no auth on the endpoints, demo admin credentials. Not for production.

# Changelog

## Unreleased

Run `python manage.py backup_db`, then `python manage.py migrate`.

### Operators, MQTT, AI and production (phases 2 to 6)

- **Accounts**: login, three roles, acknowledgment with comment, escalation at counters 1, 4 and 7, incident archive. Measures and exports now need a login.
- **MQTT**: `mqtt_subscriber`, separate firmware, LED commands from the dashboard. HTTP and MQTT share one service; only one stores at a time.
- **AI forecast** at 15 minutes, refused outside the training range. Notebook and training script in `ml/`.
- **Incident notifications** by default; the 25 °C rule moves to `NOTIFICATION_MODE=demo25`.
- **Production**: unsafe settings refuse to start, HTTPS, static files, login attempt limit, `backup_db`, optional HTTPS on the board.
- **Fixed**: a failing notification no longer returns 500 for a stored measure.

### Final acceptance

- **Acknowledgment form**: "Accusé de réception" box and "Valider" button, as in the 22 December TP, step 2.
- **Fixed**: four tests could send real alerts when `server/.env` had notifications on. The test runner now removes every credential and refuses external connections; an attempt fails the run.
- **Fixed**: a failed Telegram, ntfy or voice-call alert no longer writes the bot token or topic in the logs. All project logs hide the configured credentials.
- `backup_db`: the folder and its copies are readable only by their owner and the administrators, on Linux and Windows.
- Online on PythonAnywhere over HTTPS, checked with simulated measures. README: architecture, online address, known limitations.
- `DJANGO_DATA_DIR` keeps the database and its journal in a private folder.
- `firmware/flasher.ps1` builds and installs the HTTP, HTTPS or MQTT board program.
- `NOTIFICATIONS_ENABLED=False` stops every channel. `ALERTS_ASYNC=False` sends without threads, for hosts that have none.
- The forecast status uses the model's exact value; borderline cases are explained.
- `DEBUG=True` only answers on a local network. Settings accept exactly `True` or `False`.
- Updated static files get a new address, so browsers no longer keep the old style.
- MQTT firmware: a remote LED command blips every 2 s, so "off" cannot be read as "compliant".
- Public lot page: not indexed by search engines, server advice shown to administrators only.

### Incident core (phase 1)

- **2-8 °C rule** (limits included) in one module, `DHT/compliance.py`. Dashboard, board LED (`"alert"`), Telegram `/temp`, charts and incidents all use it.
- **Incidents**: `Incident` model and `DHT/services.py`. The first reading outside the range opens an incident, the next ones update it, the return to normal closes it. Read-only in the admin. Run `python manage.py migrate`.
- **25 °C rule** (alerts TP) kept only as the notification threshold (`/seuil`, *Alert settings*).
- **Fixed**: non-ASCII `X-Device-Key` returned 500 instead of 403; a JSON boolean was stored as 0 or 1 °C.

## 0.2.0 — Smart cold chain

- **Prediction**: linear trend over the last 15 min; the dashboard shows "Seuil atteint dans ~X min" and an early-warning alert is sent before the threshold is crossed (`ALERT_PREDICTION_MINUTES`).
- **Telegram bot** (`python manage.py telegram_bot`): `/temp`, `/graphe 1h|24h|7d` (chart image), `/seuil 28`, `/silence 30m|off`, `/lots`. Private: only `TELEGRAM_CHAT_ID` is answered.
- **Live alert settings** stored in the database (threshold, cooldown, pause), editable from Telegram or the admin.
- **Batches with QR codes**: `/lots/` and `/lot/<code>/` — allowed range, verdict (conforme / chaîne rompue), time out of range, excursions, chart with the allowed band, printable QR label.
- **Board LED**: `/post/` now returns `"alert": true|false`; the NodeMCU LED blinks fast on alert, slowly on Wi-Fi/server problems.
- **Extras**: dew point, temperature trend (°C/h) and mean kinetic temperature (MKT) on the dashboard and batch pages.
- **Security**: optional device key (`DEVICE_API_KEY` / `X-Device-Key`), `/list/?limit=N` (max 1000, default unchanged), service worker caches only the dashboard shell.

## 0.1.0 — Tutorial 1 + alerts + dashboard

- ESP8266 + DHT11 → Django REST API (`/post/`, `/list/`), admin.
- Alerts: Gmail, Telegram message, ntfy push, Telegram voice call.
- Live dashboard (French), CSV export, dark mode, installable on phone.

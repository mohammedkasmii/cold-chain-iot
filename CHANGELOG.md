# Changelog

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

# Deployment

Nothing is deployed yet. This file describes how to do it safely.

## Before going online

- [ ] **Change the administrator password.** The current one comes from the tutorial: `python manage.py changepassword <admin>`
- [ ] Delete or re-create the demo operator accounts
- [ ] New `DJANGO_SECRET_KEY` and `DEVICE_API_KEY`, used nowhere else
- [ ] Revoke the Telegram token (@BotFather, `/revoke`) and the Gmail app password if they were ever shared, and create new ones
- [ ] Back up the database

Generate a secret: `python -c "import secrets; print(secrets.token_urlsafe(50))"`

## Production settings (`server/.env`)

| Key | Value |
|---|---|
| `DJANGO_DEBUG` | `False` |
| `DJANGO_SECRET_KEY` | 50 characters or more |
| `DJANGO_ALLOWED_HOSTS` | exact host name, never `*` |
| `DEVICE_API_KEY` | 16 characters or more, same value in the board's `secrets.h` |
| `PUBLIC_BASE_URL` | `https://<host>` |

For a test on the local network without HTTPS only, add `DJANGO_HTTPS=False`.

With `DJANGO_DEBUG=True` the server answers only to local addresses.

With `DJANGO_DEBUG=False` the server **refuses to start** if one of the first four is missing or unsafe. HTTPS redirection and secure cookies are then on. The host's proxy must set `X-Forwarded-Proto` itself and drop the value sent by visitors.

## Install or update

```
pip install -r requirements.txt
python manage.py backup_db            # update only
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py check --deploy
```

Python 3.13 or 3.14. The forecast model needs the exact scikit-learn version of `requirements.txt`; after changing it, run `ml/train_model.py`.

## Backup and restore

- `python manage.py backup_db` writes a verified copy in `server/backups/`, even while the server runs.
- Copy it elsewhere too: a backup on the same disk does not survive the loss of that disk.
- Restore: stop the server and the subscriber, keep the current `db.sqlite3` under another name, delete `db.sqlite3-wal` and `db.sqlite3-shm` if present, copy the backup as `db.sqlite3`, run `migrate`, restart.

## Processes

| Process | Needed for |
|---|---|
| Web server (WSGI, `projet.wsgi`) | Everything |
| `manage.py mqtt_subscriber` | MQTT only. One instance |
| `manage.py telegram_bot` | Telegram commands only. One instance |
| Mosquitto | MQTT only |

## Where to host

| | PythonAnywhere free | PythonAnywhere Developer | Small VPS |
|---|---|---|---|
| Price seen on 2026-12-24 | 0 | 10 $/month | about 6 €/month |
| HTTPS | Included | Included | To set up (Caddy or nginx) |
| Site lifetime | 1 month | While paid | While paid |
| Python 3.13 | Yes | Yes | Yes |
| Disk (measured on Linux: 392 MB in all) | 512 MB, tight | 5 GB | Enough |
| SQLite file kept between restarts | Yes | Yes | Yes |
| Threads in the web app | **No**: `ALERTS_ASYNC=False` | **No**: same | Yes |
| Telegram, ntfy, CallMeBot | Listed on the free allowlist | Yes | Yes |
| Gmail (SMTP) | Allowed according to PythonAnywhere staff, to test | Expected, to test | Often blocked at first |
| Telegram bot, MQTT subscriber | No | One permanent task | Yes |
| MQTT broker | No | External only | Yes |

Render's free plan is not suitable: it erases the SQLite file at each restart.

**Recommendation: PythonAnywhere free, over HTTPS, with MQTT demonstrated locally.** Move to the Developer plan for one month if the quota or the speed is not enough.

### Plan

1. **Prepare**: rotate the credentials (top of this file). Create the site less than a month before the presentation.
2. **Upload** the code without `.env`, `*.sqlite3`, `backups/`, `resources/`, reports.
3. **Install**: Python 3.13 virtualenv, `pip install --no-cache-dir --no-compile -r requirements.txt`, check the quota. Without `--no-compile` the total is 472 MB instead of 392.
4. **Configure** `.env` from the prepared `server/.env.production` (ignored by Git): the production values above, plus `ALERTS_ASYNC=False`, `INGESTION_CHANNEL=http`, `MQTT_HOST=` empty.
5. **Database**: leave `DJANGO_DATA_DIR` unset, the file then stays beside `manage.py` (the setting is only for the local PC). Start with an empty one (`migrate`), then create the real accounts. Do not upload the local history without deciding to.
6. **Static files**: `collectstatic`. WhiteNoise serves them; no static mapping is needed.
7. **Web tab**: WSGI file on `projet.settings`, *Force HTTPS* on, reload.
8. **Check**: `check --deploy`, login, anonymous access refused, `/post/` with and without the key.
9. **Board**: complete `%LOCALAPPDATA%\ColdChain\secrets.https.h` (section below), run `firmware\flasher.ps1 https -Envoyer`, expect `Code HTTP : 201`.
10. **Notifications**: one real message per channel. Enable two channels at most: each may take 2 s and the board waits 5 s.
11. **Backup**: run `backup_db` and download the copy before each demonstration; the free plan has no scheduled task.

**Rollback:** `firmware\flasher.ps1 http -Envoyer` puts the local version back; the local installation is never changed by the deployment.

### Limits to accept

- One web process on the free plan: a slow notification delays the other pages for a few seconds.
- A phone hotspot or school Wi-Fi with a login page can block the board. Test on site.
- The remote LED needs MQTT, so it is shown locally only.

## The board over HTTPS

In `secrets.h`: the `https://` address, `DEVICE_API_KEY`, `USE_HTTPS`, and the root certificate of the host's authority. For PythonAnywhere it is **ISRG Root X1** (checked on 2026-12-24), from <https://letsencrypt.org/certs/isrgrootx1.pem>. The board checks the certificate, so it needs Internet access to get the time. An `http://` address is redirected and the measure is **not** stored: the LED blinks slowly.

MQTT online needs TLS (`MQTT_TLS=True`, port 8883). The MQTT firmware does not support TLS yet: keep it on the local network.

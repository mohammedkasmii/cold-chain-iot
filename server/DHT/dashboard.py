"""Data shaping for the web dashboard: periods, downsampled series, stats, alert episodes."""

from datetime import timedelta

from django.conf import settings
from django.db.models import Avg, Count, Max, Min
from django.utils import timezone

from .compliance import MAX_OK, MIN_OK, classify, is_compliant
from .forecast import forecast
from .metrics import dew_point, episodes, mean_kinetic_temperature, predict_crossing
from .models import AlertSettings, Dht11, Incident

PERIODS = {"1h": timedelta(hours=1), "24h": timedelta(hours=24), "7d": timedelta(days=7)}
DEFAULT_PERIOD = "24h"
MAX_POINTS = 240  # enough for a smooth chart, small enough to refresh every 10 s
RECENT_MEASURES = 12
MAX_EPISODES = 10
PREDICTION_WINDOW = timedelta(minutes=15)


def parse_period(value):
    return value if value in PERIODS else DEFAULT_PERIOD


def measures_since(period):
    return Dht11.objects.filter(date__gte=timezone.now() - PERIODS[period])


def downsample(rows, period):
    """Average (date, temperature, humidity) rows into at most MAX_POINTS time buckets."""
    bucket_seconds = max(10, PERIODS[period].total_seconds() / MAX_POINTS)
    buckets = {}
    for date, temperature, humidity in rows:
        key = int(date.timestamp() // bucket_seconds)
        bucket = buckets.setdefault(key, [date, 0.0, 0.0, 0])
        bucket[1] += temperature
        bucket[2] += humidity
        bucket[3] += 1
    return [
        {
            "date": first_date.isoformat(),
            "temperature": round(t_sum / n, 1),
            "humidity": round(h_sum / n, 1),
        }
        for first_date, t_sum, h_sum, n in (buckets[k] for k in sorted(buckets))
    ]


def alert_episodes(rows):
    """Readings outside 2-8 °C grouped for display (newest first). Not the stored incidents."""
    found = episodes(rows, lambda t: not is_compliant(t), limit=MAX_EPISODES)
    for episode in found:
        episode["peak"] = episode["max"]
    return found


def latest_prediction(latest):
    """Recent trend, and minutes left before the upper cold chain limit."""
    if latest is None:
        return None
    points = list(
        Dht11.objects.filter(date__gte=latest.date - PREDICTION_WINDOW)
        .order_by("date")
        .values_list("date", "temperature")
    )
    return predict_crossing(points, MAX_OK)


def current_incident():
    """The open incident stored in the database, without the operators' comments."""
    incident = Incident.objects.filter(en_cours=True).first()
    if incident is None:
        return None
    return {
        "id": incident.pk,
        "start": incident.debut.isoformat(),
        "min": incident.temperature_min,
        "max": incident.temperature_max,
        "count": incident.compteur,
        "operators": [
            {"role": o["role"], "label": o["nom"], "solicited": o["sollicite"], "ack": o["ack"]}
            for o in incident.operateurs()
        ],
    }


def dashboard_payload(period):
    period = parse_period(period)
    config = AlertSettings.load()
    queryset = measures_since(period)
    rows = list(queryset.order_by("date").values_list("date", "temperature", "humidity"))

    stats = queryset.aggregate(
        count=Count("id"),
        temperature_min=Min("temperature"),
        temperature_max=Max("temperature"),
        temperature_avg=Avg("temperature"),
        humidity_min=Min("humidity"),
        humidity_max=Max("humidity"),
        humidity_avg=Avg("humidity"),
    )
    for key in ("temperature_avg", "humidity_avg"):
        if stats[key] is not None:
            stats[key] = round(stats[key], 1)
    stats["temperature_mkt"] = mean_kinetic_temperature([t for _, t, _ in rows])

    latest = Dht11.objects.order_by("-date").first()
    now = timezone.now()
    age = (now - latest.date).total_seconds() if latest else None

    return {
        "period": period,
        "server_time": now.isoformat(),
        "normal_range": {"min": MIN_OK, "max": MAX_OK},
        "threshold": config.threshold,  # 25 °C notification rule (alerts TP), not compliance
        "warning_margin": settings.ALERT_WARNING_MARGIN,
        "prediction_minutes": settings.ALERT_PREDICTION_MINUTES,
        "offline_after": settings.SENSOR_OFFLINE_AFTER_SECONDS,
        "silenced_until": config.silenced_until.isoformat() if config.is_silenced else None,
        "latest": (
            {
                "id": latest.id,
                "temperature": latest.temperature,
                "compliance": classify(latest.temperature),
                "humidity": latest.humidity,
                "dew_point": dew_point(latest.temperature, latest.humidity),
                "date": latest.date.isoformat(),
                "age_seconds": round(age),
            }
            if latest
            else None
        ),
        "prediction": latest_prediction(latest),
        "forecast": forecast(),  # AI hint, unrelated to "incident"
        "incident": current_incident(),
        "sensor_online": age is not None and age <= settings.SENSOR_OFFLINE_AFTER_SECONDS,
        "stats": stats,
        "series": downsample(rows, period),
        "episodes": alert_episodes(rows),
        "recent": [
            {"id": m.id, "temperature": m.temperature, "humidity": m.humidity,
             "compliance": classify(m.temperature), "date": m.date.isoformat()}
            for m in Dht11.objects.order_by("-date")[:RECENT_MEASURES]
        ],
    }

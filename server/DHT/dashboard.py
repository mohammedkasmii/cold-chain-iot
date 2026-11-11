"""Data shaping for the web dashboard: periods, downsampled series, stats, alert episodes."""

from datetime import timedelta

from django.conf import settings
from django.db.models import Avg, Count, Max, Min
from django.utils import timezone

from .metrics import dew_point, episodes, mean_kinetic_temperature, predict_crossing
from .models import AlertSettings, Dht11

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


def alert_episodes(rows, threshold):
    """Readings above the threshold grouped into episodes (newest first), with their peak."""
    found = episodes(rows, lambda t: t > threshold, limit=MAX_EPISODES)
    for episode in found:
        episode["peak"] = episode["max"]
    return found


def latest_prediction(latest, threshold):
    if latest is None:
        return None
    points = list(
        Dht11.objects.filter(date__gte=latest.date - PREDICTION_WINDOW)
        .order_by("date")
        .values_list("date", "temperature")
    )
    return predict_crossing(points, threshold)


def dashboard_payload(period):
    period = parse_period(period)
    config = AlertSettings.load()
    threshold = config.threshold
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
        "threshold": threshold,
        "warning_margin": settings.ALERT_WARNING_MARGIN,
        "prediction_minutes": settings.ALERT_PREDICTION_MINUTES,
        "offline_after": settings.SENSOR_OFFLINE_AFTER_SECONDS,
        "silenced_until": config.silenced_until.isoformat() if config.is_silenced else None,
        "latest": (
            {
                "id": latest.id,
                "temperature": latest.temperature,
                "humidity": latest.humidity,
                "dew_point": dew_point(latest.temperature, latest.humidity),
                "date": latest.date.isoformat(),
                "age_seconds": round(age),
            }
            if latest
            else None
        ),
        "prediction": latest_prediction(latest, threshold),
        "sensor_online": age is not None and age <= settings.SENSOR_OFFLINE_AFTER_SECONDS,
        "stats": stats,
        "series": downsample(rows, period),
        "episodes": alert_episodes(rows, threshold),
        "recent": [
            {"id": m.id, "temperature": m.temperature, "humidity": m.humidity,
             "date": m.date.isoformat()}
            for m in Dht11.objects.order_by("-date")[:RECENT_MEASURES]
        ],
    }

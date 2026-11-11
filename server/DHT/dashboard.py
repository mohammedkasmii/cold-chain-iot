"""Data shaping for the web dashboard: periods, downsampled series, stats, alert episodes."""

from datetime import timedelta

from django.conf import settings
from django.db.models import Avg, Count, Max, Min
from django.utils import timezone

from .models import Dht11

PERIODS = {"1h": timedelta(hours=1), "24h": timedelta(hours=24), "7d": timedelta(days=7)}
DEFAULT_PERIOD = "24h"
MAX_POINTS = 240  # enough for a smooth chart, small enough to refresh every 10 s
RECENT_MEASURES = 12
MAX_EPISODES = 10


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
    """Group consecutive readings above the threshold into episodes, newest first."""
    episodes = []
    current = None
    for date, temperature, _ in rows:
        if temperature > threshold:
            if current is None:
                current = {"start": date, "end": date, "peak": temperature, "count": 0}
            current["end"] = date
            current["peak"] = max(current["peak"], temperature)
            current["count"] += 1
        elif current is not None:
            episodes.append(current)
            current = None
    ongoing = current is not None
    if ongoing:
        episodes.append(current)

    result = [
        {
            "start": e["start"].isoformat(),
            "end": e["end"].isoformat(),
            "peak": e["peak"],
            "count": e["count"],
            "ongoing": ongoing and i == len(episodes) - 1,
        }
        for i, e in enumerate(episodes)
    ]
    return list(reversed(result))[:MAX_EPISODES]


def dashboard_payload(period):
    period = parse_period(period)
    threshold = settings.ALERT_TEMPERATURE_THRESHOLD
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

    latest = Dht11.objects.order_by("-date").first()
    now = timezone.now()
    age = (now - latest.date).total_seconds() if latest else None

    return {
        "period": period,
        "server_time": now.isoformat(),
        "threshold": threshold,
        "warning_margin": settings.ALERT_WARNING_MARGIN,
        "offline_after": settings.SENSOR_OFFLINE_AFTER_SECONDS,
        "latest": (
            {
                "id": latest.id,
                "temperature": latest.temperature,
                "humidity": latest.humidity,
                "date": latest.date.isoformat(),
                "age_seconds": round(age),
            }
            if latest
            else None
        ),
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

"""AI forecast of the temperature in 15 minutes (option A of the ML tutorial).

It is a hint for the operators. It never opens an incident, never sends an alert and never replaces
the 2-8 °C rule on real measures. When the model cannot be trusted it says so instead of guessing.

Model: Random Forest trained by ml/train_model.py on one row per minute, so the board's measures
(every 10 s) are averaged per minute before being used.
"""

import hashlib
import json
import logging
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from django.db.models import Avg
from django.utils import timezone

from .compliance import HIGH, LOW, classify, is_compliant
from .models import Dht11

logger = logging.getLogger(__name__)

FOLDER = Path(__file__).resolve().parent / "ml"
DESCRIPTION = json.loads((FOLDER / "model.json").read_text(encoding="utf-8"))
MINUTE = timedelta(minutes=1)


@lru_cache(maxsize=1)
def load_model():
    """Loaded on first use: at room temperature it is never needed."""
    import joblib
    import sklearn

    if sklearn.__version__ != DESCRIPTION["sklearn"]:
        raise ValueError("model trained with another scikit-learn version: run ml/train_model.py")
    path = FOLDER / "model.joblib"
    # joblib files can execute code when loaded: accept only the file we trained.
    if hashlib.sha256(path.read_bytes()).hexdigest() != DESCRIPTION["model_sha256"]:
        raise ValueError("model.joblib does not match model.json")
    return joblib.load(path)


def unavailable(reason):
    return {"state": "unavailable", "reason": reason, "temperature": None, "risk": False,
            "minutes": DESCRIPTION["horizon_minutes"]}


def minute_average(field, end):
    return Dht11.objects.filter(date__gt=end - MINUTE, date__lte=end).aggregate(v=Avg(field))["v"]


def inside(name, *values):
    low, high = DESCRIPTION["domain"][name]
    return all(low <= v <= high for v in values)


def forecast():
    """State "ok" with a temperature, or "unavailable" with a reason:
    history (under 15 min), gap (missing minute), offline, domain (values never seen in training), model.
    """
    latest = Dht11.objects.order_by("-date").first()
    if latest is None:
        return unavailable("history")
    if (timezone.now() - latest.date).total_seconds() > settings.SENSOR_OFFLINE_AFTER_SECONDS:
        return unavailable("offline")

    temperatures = [minute_average("temperature", latest.date - timedelta(minutes=m)) for m in (0, 5, 10, 15)]
    if None in temperatures:
        start = latest.date - timedelta(minutes=15)
        return unavailable("gap" if Dht11.objects.filter(date__lte=start).exists() else "history")
    humidity = minute_average("humidity", latest.date)
    if not inside("temperature", *temperatures) or not inside("humidity", humidity):
        return unavailable("domain")

    now, *past = temperatures
    try:
        predicted = float(load_model().predict([[now, humidity, *past]])[0])
    except Exception:
        logger.exception("Forecast failed")
        return unavailable("model")
    # The model's exact value decides, never the rounded one shown on screen.
    side = {LOW: "low", HIGH: "high"}.get(classify(predicted))
    shown = round(predicted, 2)
    return {
        "state": "ok",
        "reason": None,
        "temperature": shown,
        "side": side,
        "borderline": side is not None and is_compliant(shown),  # e.g. 8.003 shown as 8.00
        # Preventive status: compliant now, not in 15 minutes. Otherwise the incident already says it.
        "risk": is_compliant(latest.temperature) and side is not None,
        "minutes": DESCRIPTION["horizon_minutes"],
    }

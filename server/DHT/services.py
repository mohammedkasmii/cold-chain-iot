"""Business logic for incoming measures, independent of how they arrive.

enregistrer_mesure() is the single entry point for HTTP (POST /post/) and MQTT (mqtt_subscriber).
It never sends notifications, so no network call happens while the database is locked: it only
leaves in mesure.evenement what alerts.notifier_mesure() has to announce afterwards.
"""

import math

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .compliance import is_compliant
from .escalation import NIVEAUX, role_nouvellement_sollicite
from .models import Dht11, Incident

INVALID_NUMBER = "Un nombre valide est requis."


def enregistrer_mesure(temperature, humidity):
    """Validate and store one measure and update the incident, all or nothing.

    Raises django.core.exceptions.ValidationError on invalid values, without any write.

    Concurrency: SQLite has no row locks (select_for_update does nothing). Transactions start with
    BEGIN IMMEDIATE (see DATABASES in settings), so the write lock is taken before the measure gets
    its date and before the open incident is read. Measures are therefore processed one at a time.
    """
    for name, value in (("temperature", temperature), ("humidity", humidity)):
        if isinstance(value, bool):  # a number for Python: True would become 1 °C
            raise ValidationError({name: INVALID_NUMBER})
    mesure = Dht11(temperature=temperature, humidity=humidity)
    mesure.full_clean()
    if not (math.isfinite(mesure.temperature) and math.isfinite(mesure.humidity)):
        raise ValidationError(INVALID_NUMBER)  # NaN passes min/max validators

    with transaction.atomic():
        mesure.save()
        mesure.evenement = traiter_mesure(mesure)
    return mesure


def traiter_mesure(mesure):
    """Open, update or close the incident for a stored measure. Call inside a transaction.

    Returns the incident if there is something to announce, else None: opening, a new role solicited,
    or closure. Measures are processed one at a time, so each of these is returned exactly once.
    """
    t = mesure.temperature
    incident = Incident.objects.filter(en_cours=True).first()
    if is_compliant(t):
        if incident is not None:
            incident.cloturer(mesure.date)
        return incident
    if incident is None:
        incident = Incident.objects.create(debut=mesure.date, temperature_min=t, temperature_max=t)
    else:
        incident.temperature_min = min(incident.temperature_min, t)
        incident.temperature_max = max(incident.temperature_max, t)
        incident.compteur += 1
        incident.save(update_fields=["temperature_min", "temperature_max", "compteur"])
    return incident if role_nouvellement_sollicite(incident.compteur) else None


class DejaAcquitte(Exception):
    """This role has already acknowledged the incident."""


def acquitter_incident(pk, role, message=""):
    """Record the acknowledgment of one role, once. Raises DejaAcquitte, or Incident.DoesNotExist.

    One conditional UPDATE, so of two simultaneous requests only one can win, and it touches only the
    columns of this role: never the end of the incident or another operator's answer. Closed incidents
    are accepted: acknowledgments are independent of closure (TP final).
    """
    n = NIVEAUX[role][0]
    saved = Incident.objects.filter(pk=pk, **{f"ack{n}": False}).update(
        **{f"ack{n}": True, f"message{n}": message, f"ack{n}_le": timezone.now()}
    )
    if not saved:
        Incident.objects.only("pk").get(pk=pk)
        raise DejaAcquitte

import secrets

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone

from .escalation import NIVEAUX, roles_sollicites

TEMPERATURE_RANGE = [MinValueValidator(-40), MaxValueValidator(80)]


class Dht11(models.Model):
    """One temperature/humidity reading sent by the ESP8266."""

    temperature = models.FloatField(validators=TEMPERATURE_RANGE, help_text="Degrees Celsius")
    humidity = models.FloatField(
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Relative humidity in %",
    )
    # Set by the server on creation; the board never sends it.
    date = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date"]
        verbose_name = "DHT11 measure"

    def __str__(self):
        return f"{self.temperature} °C / {self.humidity} %"


class Operateur(models.Model):
    """Business profile of a Django user (TP final). One operator per role, enforced by the database."""

    class Role(models.TextChoices):
        TECH = "TECH", "Technicien"
        MANAGER = "MANAGER", "Manager"
        CEO = "CEO", "Direction"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, verbose_name="utilisateur")
    role = models.CharField("rôle", max_length=10, choices=Role.choices, unique=True)
    telephone = models.CharField("téléphone", max_length=25)
    token_telegram = models.CharField("jeton Telegram", max_length=200, blank=True)
    chat_id_telegram = models.CharField("chat id Telegram", max_length=50, blank=True)

    class Meta:
        verbose_name = "opérateur"

    def __str__(self):
        return self.user.username


class Incident(models.Model):
    """One continuous period outside 2-8 °C (fields of the TP final, plus the December TP counter).

    Written by services.traiter_mesure(). There is one fridge, so at most one incident is open.
    """

    debut = models.DateTimeField("début")
    fin = models.DateTimeField(null=True, blank=True)
    en_cours = models.BooleanField("en cours", default=True)
    temperature_min = models.FloatField("température min (°C)")
    temperature_max = models.FloatField("température max (°C)")
    compteur = models.PositiveIntegerField("mesures consécutives hors plage", default=1)
    ack1 = models.BooleanField("accusé opérateur 1", default=False)
    ack2 = models.BooleanField("accusé opérateur 2", default=False)
    ack3 = models.BooleanField("accusé opérateur 3", default=False)
    ack1_le = models.DateTimeField("accusé 1 le", null=True, blank=True)
    ack2_le = models.DateTimeField("accusé 2 le", null=True, blank=True)
    ack3_le = models.DateTimeField("accusé 3 le", null=True, blank=True)
    message1 = models.TextField("commentaire opérateur 1", blank=True)
    message2 = models.TextField("commentaire opérateur 2", blank=True)
    message3 = models.TextField("commentaire opérateur 3", blank=True)
    duree = models.DurationField("durée", null=True, blank=True)

    class Meta:
        ordering = ["-debut"]
        constraints = [
            models.UniqueConstraint(
                fields=["en_cours"], condition=models.Q(en_cours=True), name="un_seul_incident_en_cours",
            ),
        ]

    def __str__(self):
        return f"Incident {self.pk} ({'en cours' if self.en_cours else 'clôturé'})"

    def cloturer(self, instant):
        """Close the incident. Does nothing if it is already closed."""
        if self.en_cours:
            self.fin = max(instant, self.debut)  # the PC clock may have been moved back
            self.duree = self.fin - self.debut
            self.en_cours = False
            # Only these fields: an acknowledgment saved meanwhile must survive.
            self.save(update_fields=["fin", "duree", "en_cours"])

    def operateurs(self):
        """State of the three roles, for the pages: solicited or not, acknowledged or not."""
        sollicites = roles_sollicites(self.compteur)
        return [
            {
                "role": role,
                "nom": Operateur.Role(role).label,
                "sollicite": role in sollicites,
                "ack": getattr(self, f"ack{n}"),
                "ack_le": getattr(self, f"ack{n}_le"),
                "message": getattr(self, f"message{n}"),
            }
            for role, (n, _) in NIVEAUX.items()
        ]


class AlertSettings(models.Model):
    """Single row for the notification rule of the alerts TP (25 °C by default).

    Editable from Telegram and the admin. It never decides compliance: see compliance.py.
    """

    threshold = models.FloatField("seuil (°C)", validators=TEMPERATURE_RANGE)
    cooldown_seconds = models.PositiveIntegerField("délai entre deux alertes (s)")
    silenced_until = models.DateTimeField("alertes en pause jusqu'à", null=True, blank=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "alert settings"
        verbose_name_plural = "alert settings"

    def __str__(self):
        return f"Seuil {self.threshold} °C"

    @classmethod
    def load(cls):
        """Return the settings row, created from .env defaults the first time."""
        obj, _ = cls.objects.get_or_create(
            pk=1,
            defaults={
                "threshold": settings.ALERT_TEMPERATURE_THRESHOLD,
                "cooldown_seconds": settings.ALERT_COOLDOWN_SECONDS,
            },
        )
        return obj

    @property
    def is_silenced(self):
        return self.silenced_until is not None and self.silenced_until > timezone.now()


def new_batch_code():
    return secrets.token_urlsafe(6)


class Batch(models.Model):
    """A product batch followed through the cold chain, traceable by QR code."""

    name = models.CharField("nom du lot", max_length=100)
    product = models.CharField("produit", max_length=100, blank=True)
    min_temperature = models.FloatField("température min (°C)", default=2, validators=TEMPERATURE_RANGE)
    max_temperature = models.FloatField("température max (°C)", default=8, validators=TEMPERATURE_RANGE)
    start = models.DateTimeField("début du suivi", default=timezone.now)
    end = models.DateTimeField("fin du suivi", null=True, blank=True, help_text="Vide = suivi en cours")
    code = models.CharField(max_length=16, unique=True, default=new_batch_code, editable=False)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-start"]
        verbose_name = "lot"

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("batch-detail", args=[self.code])

    @property
    def is_ongoing(self):
        return self.end is None or self.end > timezone.now()

    def measures(self):
        queryset = Dht11.objects.filter(date__gte=self.start)
        if self.end:
            queryset = queryset.filter(date__lte=self.end)
        return queryset.order_by("date")

    def clean(self):
        if self.min_temperature >= self.max_temperature:
            raise ValidationError("La température min doit être inférieure à la température max.")
        if self.end and self.end <= self.start:
            raise ValidationError("La fin du suivi doit être après le début.")

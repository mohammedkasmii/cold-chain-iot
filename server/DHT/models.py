import secrets

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone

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


class AlertSettings(models.Model):
    """Single row holding the live alert settings (editable from Telegram and the admin)."""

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

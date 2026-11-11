from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Dht11(models.Model):
    """One temperature/humidity reading sent by the ESP8266."""

    temperature = models.FloatField(
        validators=[MinValueValidator(-40), MaxValueValidator(80)],
        help_text="Degrees Celsius",
    )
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

"""The one place that decides whether a temperature respects the cold chain.

Final project rule: 2 °C to 8 °C, both limits included. Everything that shows or acts on
compliance (incidents, dashboard, board LED, Telegram, charts) must use this module.

Not to be confused with AlertSettings.threshold, the 25 °C rule of the alerts TP: that one only
decides when demonstration notifications are sent.
"""

MIN_OK = 2.0
MAX_OK = 8.0

LOW, NORMAL, HIGH = "low", "normal", "high"


def classify(temperature, minimum=MIN_OK, maximum=MAX_OK):
    """LOW, NORMAL or HIGH. A product batch may pass its own range."""
    if temperature < minimum:
        return LOW
    if temperature > maximum:
        return HIGH
    return NORMAL


def is_compliant(temperature, minimum=MIN_OK, maximum=MAX_OK):
    return classify(temperature, minimum, maximum) == NORMAL

from django import template

from DHT.batches import human_duration

register = template.Library()


@register.filter
def duree(value):
    """timedelta -> "42 s", "12 min" or "3 h 05"; empty while the incident is open."""
    return "" if value is None else human_duration(round(value.total_seconds()))

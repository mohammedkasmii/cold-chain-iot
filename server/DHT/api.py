import csv

from django.http import HttpResponse
from django.utils import timezone
from rest_framework import generics
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .alerts import notify_if_too_hot
from .dashboard import dashboard_payload, measures_since, parse_period
from .models import Dht11
from .serializers import DHT11serialize


@api_view(["GET"])
def Dlist(request):
    """GET /list/ — every stored measure, newest first."""
    all_data = Dht11.objects.all()
    data = DHT11serialize(all_data, many=True).data
    return Response({"data": data})


class Dhtviews(generics.CreateAPIView):
    """POST /post/ — store one measure sent by the ESP8266 (returns 201)."""

    queryset = Dht11.objects.all()
    serializer_class = DHT11serialize

    def perform_create(self, serializer):
        measure = serializer.save()
        notify_if_too_hot(measure)


@api_view(["GET"])
def dashboard_data(request):
    """GET /dashboard-data/?period=1h|24h|7d — everything the dashboard needs in one call."""
    return Response(dashboard_payload(request.query_params.get("period")))


@api_view(["GET"])
def export_csv(request):
    """GET /export.csv?period=1h|24h|7d — measures of the period as a CSV download."""
    period = parse_period(request.query_params.get("period"))
    filename = f"cold-chain-{period}-{timezone.localdate():%Y-%m-%d}.csv"
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.write("﻿")  # BOM so Excel opens accents and °C correctly

    writer = csv.writer(response, delimiter=";")
    writer.writerow(["id", "date", "temperature_c", "humidite_pct"])
    for measure in measures_since(period).order_by("date"):
        writer.writerow([
            measure.id,
            timezone.localtime(measure.date).strftime("%Y-%m-%d %H:%M:%S"),
            measure.temperature,
            measure.humidity,
        ])
    return response

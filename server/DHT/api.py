import csv

from django.conf import settings
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .alerts import notifier_mesure
from .compliance import is_compliant
from .dashboard import dashboard_payload, measures_since, parse_period
from .models import Dht11
from .permissions import HasDeviceKey
from .serializers import DHT11serialize
from .services import enregistrer_mesure


LIST_MAX_LIMIT = 1000


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def Dlist(request):
    """GET /list/ — every stored measure, newest first. Optional ?limit=N (max 1000)."""
    all_data = Dht11.objects.all()
    limit = request.query_params.get("limit")
    if limit is not None:
        try:
            all_data = all_data[: max(1, min(int(limit), LIST_MAX_LIMIT))]
        except ValueError:
            return Response({"detail": "limit doit être un entier."}, status=status.HTTP_400_BAD_REQUEST)
    data = DHT11serialize(all_data, many=True).data
    return Response({"data": data})


class Dhtviews(generics.CreateAPIView):
    """POST /post/ — store one measure sent by the ESP8266 (returns 201).

    The response adds "alert": true/false so the board can blink its LED: true outside 2-8 °C.
    """

    queryset = Dht11.objects.all()
    serializer_class = DHT11serialize
    permission_classes = [HasDeviceKey]

    def perform_create(self, serializer):
        measure = serializer.instance = enregistrer_mesure(**serializer.validated_data)
        self.alert_active = not is_compliant(measure.temperature)
        notifier_mesure(measure)  # after the transaction: it must not hold the database lock

    def create(self, request, *args, **kwargs):
        if settings.INGESTION_CHANNEL != "http":
            return Response({"detail": "Les mesures arrivent par MQTT (INGESTION_CHANNEL)."},
                            status=status.HTTP_409_CONFLICT)
        response = super().create(request, *args, **kwargs)
        response.data["alert"] = self.alert_active
        return response


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def dashboard_data(request):
    """GET /dashboard-data/?period=1h|24h|7d — everything the dashboard needs in one call."""
    return Response(dashboard_payload(request.query_params.get("period")))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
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

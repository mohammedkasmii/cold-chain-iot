from django.urls import path

from . import views
from .api import Dhtviews, Dlist, dashboard_data, export_csv

urlpatterns = [
    # Dashboard (web UI)
    path("", views.dashboard, name="dashboard"),
    path("sw.js", views.service_worker, name="service-worker"),
    path("manifest.webmanifest", views.manifest, name="manifest"),
    # Product batches traceable by QR code
    path("lots/", views.batch_list, name="batch-list"),
    path("lot/<str:code>/", views.batch_detail, name="batch-detail"),
    path("lot/<str:code>/qr.svg", views.batch_qr, name="batch-qr"),
    # API used by the ESP8266 (unchanged) and the dashboard
    path("list/", Dlist, name="dht-list"),
    path("post/", Dhtviews.as_view(), name="dht-create"),
    path("dashboard-data/", dashboard_data, name="dashboard-data"),
    path("export.csv", export_csv, name="export-csv"),
]

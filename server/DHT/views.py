from django.shortcuts import render
from django.views.decorators.cache import never_cache


def dashboard(request):
    return render(request, "DHT/dashboard.html")


@never_cache
def service_worker(request):
    # Served from the site root so its scope covers the whole dashboard.
    return render(request, "DHT/sw.js", content_type="application/javascript")


def manifest(request):
    return render(request, "DHT/manifest.webmanifest", content_type="application/manifest+json")

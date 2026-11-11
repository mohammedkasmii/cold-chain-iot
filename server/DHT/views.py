from django.contrib.admin.views.decorators import staff_member_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache

from .batches import batch_public_url, batch_report, qr_svg
from .models import Batch


def dashboard(request):
    return render(request, "DHT/dashboard.html", {"nav": "dashboard"})


# The list reveals every batch code, so it is staff-only; a batch page stays reachable by its QR code.
@staff_member_required
def batch_list(request):
    batches = [(batch, batch_report(batch)) for batch in Batch.objects.all()]
    return render(request, "DHT/batch_list.html", {"nav": "batches", "batches": batches})


def batch_detail(request, code):
    batch = get_object_or_404(Batch, code=code)
    report = batch_report(batch)
    return render(request, "DHT/batch_detail.html", {
        "nav": "batches",
        "batch": batch,
        "report": report,
        "chart": {
            "series": report["series"],
            "min": batch.min_temperature,
            "max": batch.max_temperature,
        },
        "public_url": batch_public_url(request, batch),
    })


def batch_qr(request, code):
    batch = get_object_or_404(Batch, code=code)
    return HttpResponse(qr_svg(batch_public_url(request, batch)), content_type="image/svg+xml")


@never_cache
def service_worker(request):
    # Served from the site root so its scope covers the whole dashboard.
    return render(request, "DHT/sw.js", content_type="application/javascript")


def manifest(request):
    return render(request, "DHT/manifest.webmanifest", content_type="application/manifest+json")

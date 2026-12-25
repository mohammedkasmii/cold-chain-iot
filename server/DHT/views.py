from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .batches import batch_public_url, batch_report, qr_svg
from .forms import AcquittementForm
from .models import Batch, Incident, Operateur
from .mqtt import LED_STATES, publish_led
from .services import DejaAcquitte, acquitter_incident

INCIDENTS_PER_PAGE = 20


def operator_required(view):
    """Signed in with an Operateur profile, passed to the view as request.profil; 403 without one."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        request.profil = Operateur.objects.filter(user=request.user).first()
        if request.profil is None:
            raise PermissionDenied("Profil opérateur requis pour consulter les incidents.")
        return view(request, *args, **kwargs)
    return login_required(wrapper)


@login_required
def dashboard(request):
    return render(request, "DHT/dashboard.html", {"nav": "dashboard", "led_enabled": bool(settings.MQTT_HOST)})


def ack_pending(incident, profil):
    """True when this operator has not acknowledged this incident yet."""
    return any(o["role"] == profil.role and not o["ack"] for o in incident.operateurs())


@operator_required
def incidents(request):
    queryset = Incident.objects.all()
    current = queryset.filter(en_cours=True).first()
    return render(request, "DHT/incidents.html", {
        "nav": "incidents",
        "ouverts": queryset.filter(en_cours=True).count(),
        "clotures": queryset.filter(en_cours=False).count(),
        "current": current,
        "form": AcquittementForm() if current and ack_pending(current, request.profil) else None,
        "page": Paginator(queryset, INCIDENTS_PER_PAGE).get_page(request.GET.get("page")),
    })


@operator_required
def incident_archive(request):
    closed = Incident.objects.filter(en_cours=False).order_by("-fin")
    return render(request, "DHT/incident_archive.html", {
        "nav": "incidents",
        "page": Paginator(closed, INCIDENTS_PER_PAGE).get_page(request.GET.get("page")),
    })


def render_incident(request, incident, form=None, status=200):
    if form is None and ack_pending(incident, request.profil):
        form = AcquittementForm()
    return render(request, "DHT/incident_detail.html",
                  {"nav": "incidents", "incident": incident, "form": form}, status=status)


@operator_required
def incident_detail(request, pk):
    return render_incident(request, get_object_or_404(Incident, pk=pk))


@operator_required
@require_POST
def acquitter(request, pk):
    form = AcquittementForm(request.POST)
    if not form.is_valid():
        return render_incident(request, get_object_or_404(Incident, pk=pk), form, status=400)
    try:
        # The role comes from the signed-in user, never from the request.
        acquitter_incident(pk, request.profil.role, form.cleaned_data["message"])
    except Incident.DoesNotExist:
        raise Http404
    except DejaAcquitte:
        raise PermissionDenied("Votre rôle a déjà acquitté cet incident. Le premier message est conservé.")
    messages.success(request, f"Incident {pk} acquitté.")
    return redirect("incidents")


@operator_required
@require_POST
def led_command(request):
    if not settings.MQTT_HOST:
        raise Http404
    state = request.POST.get("state", "")
    if state not in LED_STATES:
        return HttpResponseBadRequest("state doit être ON, OFF ou AUTO")
    try:
        publish_led(state)
    except OSError:  # includes TimeoutError and refused connections
        messages.error(request, "Commande non envoyée : le broker MQTT ne répond pas.")
    else:
        # The broker has it; nothing proves that the board is connected and applied it.
        messages.success(request, f"Commande LED {state} transmise au broker MQTT.")
    return redirect("dashboard")


# The list reveals every batch code, so it is staff-only; a batch page stays reachable by its QR code.
@login_required
def batch_list(request):
    if not request.user.is_staff:
        raise PermissionDenied("La liste des lots est réservée aux administrateurs.")
    batches = [(batch, batch_report(batch)) for batch in Batch.objects.all()]
    return render(request, "DHT/batch_list.html", {"nav": "batches", "batches": batches})


# Public on purpose: opened by whoever scans the parcel's QR code. The random code is the key.
def batch_detail(request, code):
    batch = get_object_or_404(Batch, code=code)
    report = batch_report(batch)
    response = render(request, "DHT/batch_detail.html", {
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
    response["X-Robots-Tag"] = "noindex"  # the link is the key: keep it out of search engines
    return response


def batch_qr(request, code):
    batch = get_object_or_404(Batch, code=code)
    return HttpResponse(qr_svg(batch_public_url(request, batch)), content_type="image/svg+xml")


@never_cache
def service_worker(request):
    # Served from the site root so its scope covers the whole dashboard.
    return render(request, "DHT/sw.js", content_type="application/javascript")


def manifest(request):
    return render(request, "DHT/manifest.webmanifest", content_type="application/manifest+json")

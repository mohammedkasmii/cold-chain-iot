import ipaddress

from django.conf import settings
from django.http import HttpResponseForbidden
from django.utils.cache import add_never_cache_headers


class LocalOnlyInDebug:
    """DEBUG=True shows internals in its error pages: answer only to local names and addresses, so a
    lab configuration copied to a public host refuses every page instead of leaking them."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if settings.DEBUG and not self.is_local(request.get_host()):
            return HttpResponseForbidden("DJANGO_DEBUG=True : reseau local uniquement. Voir DEPLOYMENT.md.")
        return self.get_response(request)

    @staticmethod
    def is_local(host):
        name = host[1:host.index("]")] if host.startswith("[") else host.partition(":")[0]
        try:
            return not ipaddress.ip_address(name).is_global
        except ValueError:
            return "." not in name or name.endswith((".local", ".localhost"))


class NoStoreWhenSignedIn:
    """Pages of a signed-in user are never stored, so the Back button shows nothing after logout."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.user.is_authenticated:
            add_never_cache_headers(response)
        return response

import hmac

from django.conf import settings
from rest_framework.permissions import BasePermission


class HasDeviceKey(BasePermission):
    """When DEVICE_API_KEY is set, only requests carrying it in X-Device-Key may post readings."""

    message = "Clé d'appareil manquante ou invalide (en-tête X-Device-Key)."

    def has_permission(self, request, view):
        expected = settings.DEVICE_API_KEY
        if not expected:
            return True
        received = request.headers.get("X-Device-Key", "")
        # Compare bytes: compare_digest raises TypeError on non-ASCII text.
        return hmac.compare_digest(received.encode("utf-8", "replace"), expected.encode("utf-8", "replace"))

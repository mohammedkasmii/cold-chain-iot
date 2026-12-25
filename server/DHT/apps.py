from django.apps import AppConfig


class DhtConfig(AppConfig):
    name = 'DHT'

    def ready(self):
        from . import login_limit  # noqa: F401  (connects its signals)

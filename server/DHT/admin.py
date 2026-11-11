from django.contrib import admin
from django.utils.html import format_html

from .models import AlertSettings, Batch, Dht11


@admin.register(Dht11)
class Dht11Admin(admin.ModelAdmin):
    list_display = ["id", "temperature", "humidity", "date"]
    list_filter = ["date"]


@admin.register(AlertSettings)
class AlertSettingsAdmin(admin.ModelAdmin):
    list_display = ["threshold", "cooldown_seconds", "silenced_until", "updated"]

    def has_add_permission(self, request):
        return not AlertSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Batch)
class BatchAdmin(admin.ModelAdmin):
    list_display = ["name", "product", "min_temperature", "max_temperature", "start", "end", "page"]
    search_fields = ["name", "product"]
    readonly_fields = ["page"]

    @admin.display(description="Page de traçabilité")
    def page(self, obj):
        if not obj.pk:
            return "Disponible après l'enregistrement."
        return format_html('<a href="{}" target="_blank">Ouvrir la page et le QR code</a>', obj.get_absolute_url())

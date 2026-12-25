from django import forms
from django.contrib import admin
from django.utils.html import format_html

from .models import AlertSettings, Batch, Dht11, Incident, Operateur


@admin.register(Dht11)
class Dht11Admin(admin.ModelAdmin):
    list_display = ["id", "temperature", "humidity", "date"]
    list_filter = ["date"]


@admin.register(Incident)
class IncidentAdmin(admin.ModelAdmin):
    """Read-only: incidents are written by the measures, acknowledgments by the operators."""

    list_display = [
        "id", "en_cours", "debut", "fin", "duree", "temperature_min", "temperature_max", "compteur",
        "ack1", "ack2", "ack3",
    ]
    list_filter = ["en_cours", "debut"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class OperateurForm(forms.ModelForm):
    token_telegram = forms.CharField(
        label="Jeton Telegram", required=False, max_length=200,
        widget=forms.PasswordInput(attrs={"autocomplete": "off"}),
        help_text="Jamais réaffiché. Laisser vide pour conserver le jeton enregistré.",
    )

    class Meta:
        model = Operateur
        fields = ["user", "role", "telephone", "token_telegram", "chat_id_telegram"]

    def clean_token_telegram(self):
        return self.cleaned_data["token_telegram"] or self.instance.token_telegram


@admin.register(Operateur)
class OperateurAdmin(admin.ModelAdmin):
    form = OperateurForm
    list_display = ["user", "role", "telephone"]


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

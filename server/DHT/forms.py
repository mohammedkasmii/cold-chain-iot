from django import forms


class AcquittementForm(forms.Form):
    """Box, comment and "Valider" button of the 22 December TP. The comment is optional in both TPs."""

    accuse = forms.BooleanField(
        label="Accusé de réception",
        error_messages={"required": "Cochez « Accusé de réception » pour valider."},
    )
    message = forms.CharField(
        label="Commentaire (optionnel)", required=False, max_length=1000,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Votre message"}),
    )

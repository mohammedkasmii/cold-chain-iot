from django import forms


class AcquittementForm(forms.Form):
    """The comment is optional in both TPs ("Commentaire (optionnel)")."""

    message = forms.CharField(
        label="Commentaire (optionnel)", required=False, max_length=1000,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Votre message"}),
    )

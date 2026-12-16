"""Forms for claims and the manufacturer's claim review."""

from django import forms

from core.validators import validate_claim_attachment

from .models import Claim


class ClaimForm(forms.Form):
    issue_description = forms.CharField(label="Describe the problem", min_length=20, max_length=2000,
                                        widget=forms.Textarea(attrs={"rows": 5, "placeholder": "What is wrong, when did it start, and how are you using the product?"}))
    attachment = forms.FileField(required=False, label="Photo or document",
                                 help_text="Optional. JPG, PNG, WEBP or PDF up to 5 MB.",
                                 validators=[validate_claim_attachment],
                                 widget=forms.ClearableFileInput(attrs={"accept": "image/*,application/pdf"}))


class ClaimStatusForm(forms.Form):
    status = forms.ChoiceField(choices=[])
    note = forms.CharField(required=False, max_length=2000, label="Note to customer and retailer",
                           widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, claim=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["status"].choices = [(s.value, s.label) for s in claim.allowed_next_statuses()]

    def clean(self):
        data = super().clean()
        if data.get("status") == Claim.Status.REJECTED and not data.get("note", "").strip():
            self.add_error("note", "A reason is required when rejecting a claim.")
        return data

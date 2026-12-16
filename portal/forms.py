"""Forms for the public customer portal."""

from django import forms

from core.identifiers import normalize_cnic


class LookupForm(forms.Form):
    unit_id = forms.CharField(label="12-digit product ID", max_length=20,
                              widget=forms.TextInput(attrs={"placeholder": "482 017 395 621", "inputmode": "numeric", "autocomplete": "off"}))

    def clean_unit_id(self):
        digits = "".join(ch for ch in self.cleaned_data["unit_id"] if ch.isdigit())
        if len(digits) != 12:
            raise forms.ValidationError("Product IDs have exactly 12 digits.")
        return digits


class CNICForm(forms.Form):
    cnic = forms.CharField(label="CNIC used at purchase", max_length=15,
                           widget=forms.TextInput(attrs={"placeholder": "35202-1234567-1", "inputmode": "numeric", "autocomplete": "off"}))
    channel = forms.ChoiceField(choices=[("sms", "SMS to my mobile"), ("email", "Email")], initial="sms", widget=forms.RadioSelect)

    def clean_cnic(self):
        return normalize_cnic(self.cleaned_data["cnic"])

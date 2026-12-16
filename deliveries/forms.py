"""Forms for delivery contacts and delivery actions."""

from django import forms

from core.identifiers import normalize_pk_mobile

from .models import DeliveryContact


class DeliveryContactForm(forms.ModelForm):
    class Meta:
        model = DeliveryContact
        fields = ["name", "mobile"]
        widgets = {"mobile": forms.TextInput(attrs={"placeholder": "0300 1234567", "inputmode": "tel"})}

    def __init__(self, *args, retailer=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.retailer = retailer

    def clean_mobile(self):
        mobile = normalize_pk_mobile(self.cleaned_data["mobile"])
        if DeliveryContact.objects.filter(retailer=self.retailer, mobile=mobile).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("You already saved a contact with this number.")
        return mobile


class DispatchForm(forms.Form):
    contact = forms.ModelChoiceField(queryset=DeliveryContact.objects.none(), empty_label="Choose a delivery person")

    def __init__(self, *args, retailer=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["contact"].queryset = DeliveryContact.objects.filter(retailer=retailer, is_active=True)


class OTPForm(forms.Form):
    code = forms.RegexField(regex=r"^\d{6}$", max_length=6, error_messages={"invalid": "Enter the 6-digit code."})

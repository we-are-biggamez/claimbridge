"""Forms for the retailer's own SMS and SMTP settings (PRD FR-07)."""

from django import forms
from django.conf import settings

from core.identifiers import normalize_pk_mobile


class SMSSettingsForm(forms.Form):
    api_key = forms.CharField(label="Veevo Tech API key", required=False, max_length=200,
                              widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "off", "placeholder": "Paste your API key"}),
                              help_text="Leave empty to keep the saved key.")
    sender_id = forms.CharField(label="Sender ID / mask", required=False, max_length=32,
                                help_text="Only if Veevo Tech approved a sender ID for your account.")


class EmailSettingsForm(forms.Form):
    smtp_host = forms.CharField(label="SMTP host", max_length=255, widget=forms.TextInput(attrs={"placeholder": "smtp.gmail.com"}))
    smtp_port = forms.TypedChoiceField(label="Port", coerce=int, choices=[(587, "587 (STARTTLS)"), (465, "465 (SSL)")], initial=587)
    smtp_username = forms.CharField(label="Username", max_length=255, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    smtp_password = forms.CharField(label="Password / app password", required=False, max_length=255,
                                    widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"}),
                                    help_text="Leave empty to keep the saved password.")
    smtp_from_email = forms.EmailField(label="Sender email")
    send_warranty_email = forms.BooleanField(required=False, label="Email the warranty card to customers after each sale")

    def clean_smtp_host(self):
        host = self.cleaned_data["smtp_host"].strip().lower()
        # Block obviously internal hosts so the server can't be used to probe its own network.
        if host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"} or host.endswith(".local") or host.startswith(("10.", "192.168.", "169.254.")):
            raise forms.ValidationError("Use your email provider's public SMTP host.")
        return host

    def clean_smtp_port(self):
        port = self.cleaned_data["smtp_port"]
        if port not in settings.ALLOWED_SMTP_PORTS:
            raise forms.ValidationError("Use port 587 or 465.")
        return port


class TestSMSForm(forms.Form):
    to = forms.CharField(label="Send test SMS to", max_length=20, widget=forms.TextInput(attrs={"placeholder": "0300 1234567"}))

    def clean_to(self):
        return normalize_pk_mobile(self.cleaned_data["to"])


class TestEmailForm(forms.Form):
    to = forms.EmailField(label="Send test email to")

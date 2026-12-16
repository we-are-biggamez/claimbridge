"""
Forms for registration, login and the business profile.

Django forms do two jobs:
  1. render HTML inputs (with the CSS class we choose in `widgets`)
  2. VALIDATE submitted data on the server: each `clean_<field>()` method
     checks one field, and `clean()` checks fields together. If validation
     fails, `form.errors` is filled and the template shows the messages.
Browser-side checks can be bypassed, so these server checks are what really protects data.
"""

from django import forms
from django.contrib.auth import authenticate, password_validation
from django.core.exceptions import ValidationError

from core.identifiers import normalize_pk_mobile
from core.validators import validate_image_file

from .models import Organization, User


class RegistrationForm(forms.Form):
    """
    One form that creates BOTH the owner User and the Organization
    (Figma frames "Auth / Register · Manufacturer" and "· Retailer").
    Sections: Account, Business (or Store) profile and, for manufacturers,
    Warranty support. Fields that only one role uses are removed in __init__.
    """

    # Account
    business_name = forms.CharField(label="Business name", max_length=150,
                                    widget=forms.TextInput(attrs={"placeholder": "e.g. Nova Appliances", "autocomplete": "organization"}))
    email = forms.EmailField(label="Contact email", widget=forms.EmailInput(attrs={"autocomplete": "email", "placeholder": "you@company.pk"}))
    password1 = forms.CharField(label="Password", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
                                help_text="At least 10 characters. Avoid common or all-number passwords.")
    password2 = forms.CharField(label="Confirm password", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    # Business / store profile
    store_name = forms.CharField(label="Store name (as printed on cards)", max_length=150,
                                 widget=forms.TextInput(attrs={"placeholder": "e.g. City Electronics"}))
    phone = forms.CharField(label="Contact phone", max_length=20, widget=forms.TextInput(attrs={"placeholder": "0300 1234567", "autocomplete": "tel"}))
    city = forms.CharField(max_length=80, widget=forms.TextInput(attrs={"placeholder": "e.g. Lahore", "autocomplete": "address-level2"}))
    logo = forms.ImageField(required=False, validators=[validate_image_file],
                            widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp", "data-preview": "logo-preview"}))
    address = forms.CharField(label="Business address", max_length=255, required=False,
                              widget=forms.TextInput(attrs={"placeholder": "e.g. Plot 14, Sundar Industrial Estate"}))
    # Warranty support (manufacturers only): printed on every warranty card
    support_email = forms.EmailField(label="Support email", required=False, widget=forms.EmailInput(attrs={"placeholder": "support@company.pk"}))
    support_phone = forms.CharField(label="Support phone", max_length=20, required=False, widget=forms.TextInput(attrs={"placeholder": "0300 1112233"}))
    accept_terms = forms.BooleanField(label="I confirm I am authorised to register this business and accept the ClaimBridge terms and privacy notice.")

    def __init__(self, *args, role=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.role = role
        # The page heading follows the business name as it is typed ("Register Nova Appliances").
        self.fields["business_name"].widget.attrs.update({"data-mirror": "#register-title", "data-mirror-format": "Register {}"})
        if role == "retailer":
            # Retailers print their store name on cards; support contacts are the store's own phone and email.
            self.fields.pop("support_email")
            self.fields.pop("support_phone")
            self.fields["logo"].label = "Store logo"
            self.fields["address"].label = "Store address"
            self.fields["address"].widget.attrs["placeholder"] = "e.g. Shop 7, Hall Road, Lahore"
        else:
            self.fields.pop("store_name")

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("An account with this email already exists. Try signing in.")
        return email

    def clean_phone(self):
        return normalize_pk_mobile(self.cleaned_data["phone"])

    def clean_support_phone(self):
        value = self.cleaned_data.get("support_phone", "")
        return normalize_pk_mobile(value) if value else ""

    def clean(self):
        data = super().clean()
        p1, p2 = data.get("password1"), data.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "The two passwords do not match.")
        elif p1:
            # Runs the validators from settings.AUTH_PASSWORD_VALIDATORS.
            temp_user = User(email=data.get("email", ""), full_name=data.get("business_name", ""))
            try:
                password_validation.validate_password(p1, temp_user)
            except ValidationError as exc:
                self.add_error("password1", exc)
        return data


class LoginForm(forms.Form):
    email = forms.EmailField(widget=forms.EmailInput(attrs={"autocomplete": "email", "placeholder": "you@company.pk", "autofocus": True}))
    password = forms.CharField(widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))
    remember = forms.BooleanField(required=False, label="Keep me signed in on this device")

    def __init__(self, *args, request=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request
        self.user = None

    def clean(self):
        data = super().clean()
        email, password = data.get("email"), data.get("password")
        if email and password:
            # authenticate() hashes the typed password and compares it with the stored hash.
            self.user = authenticate(self.request, email=email.lower(), password=password)
            if self.user is None:
                # Generic message: never reveal whether the email exists.
                raise ValidationError("Email or password is incorrect. Check both and try again.")
        return data


class OrganizationProfileForm(forms.ModelForm):
    """Business profile. Manufacturers also manage the support details printed on warranty cards."""

    class Meta:
        model = Organization
        fields = ["name", "legal_name", "contact_email", "phone", "city", "address", "description", "logo",
                  "support_email", "support_phone", "website"]
        labels = {"name": "Business name", "legal_name": "Registered business name", "description": "About the business"}
        widgets = {"description": forms.Textarea(attrs={"rows": 3}), "logo": forms.ClearableFileInput(attrs={"accept": "image/*", "data-preview": "logo-preview"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.is_retailer:
            # Retailers don't publish separate support contacts in this MVP.
            for name in ("support_email", "support_phone"):
                self.fields.pop(name)
        else:
            self.fields["support_phone"].help_text = "Printed on warranty cards and the public product page."

    def clean_phone(self):
        return normalize_pk_mobile(self.cleaned_data["phone"])

    def clean_support_phone(self):
        value = self.cleaned_data.get("support_phone")
        return normalize_pk_mobile(value) if value else ""


class AccountForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["full_name"]
        labels = {"full_name": "Your name"}


class PartnershipRequestForm(forms.Form):
    message = forms.CharField(required=False, max_length=1000,
                              widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Introduce your store, location and the products you want to sell."}))


class ResponseNoteForm(forms.Form):
    note = forms.CharField(required=False, max_length=500, widget=forms.Textarea(attrs={"rows": 3}))

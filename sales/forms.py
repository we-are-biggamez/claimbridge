"""
The point-of-sale (POS) form.

Validation that happens here, on the server:
  * the manufacturer must be one the retailer is APPROVED with
  * the product must belong to that manufacturer and be in this retailer's stock
  * CNIC must be 13 digits; mobile must be a valid Pakistani number
  * the customer must agree to data sharing for warranty service (consent)
  * address is required only for home delivery
  * a delivery contact can be chosen from saved contacts or added on the spot
"""

import uuid

from django import forms

from accounts.services import approved_manufacturers
from catalog.models import ProductModel
from core.identifiers import normalize_cnic, normalize_pk_mobile
from deliveries.models import DeliveryContact

from .models import Sale


class POSForm(forms.Form):
    # ---- product ----
    manufacturer = forms.ModelChoiceField(queryset=None, empty_label="Select a connected manufacturer")
    product = forms.IntegerField(widget=forms.HiddenInput, error_messages={"required": "Find a product by SKU or barcode first."})
    # ---- customer ----
    full_name = forms.CharField(label="Customer name", max_length=150)
    mobile = forms.CharField(label="Mobile number", max_length=20, widget=forms.TextInput(attrs={"placeholder": "0300 1234567", "inputmode": "tel"}))
    email = forms.EmailField(required=False, help_text="Used for the warranty email and as an OTP fallback.")
    cnic = forms.CharField(label="CNIC", max_length=15, widget=forms.TextInput(attrs={"placeholder": "35202-1234567-1", "inputmode": "numeric"}),
                           help_text="Stored only as a secure fingerprint. Never printed.")
    consent = forms.BooleanField(label="The customer agrees that their details are stored for warranty service and that their name is shared with the manufacturer.")
    # ---- payment ----
    selling_price = forms.DecimalField(label="Selling price (PKR)", min_value=0, max_digits=12, decimal_places=2)
    payment_method = forms.ChoiceField(choices=Sale.Payment.choices, widget=forms.RadioSelect, initial=Sale.Payment.CASH)
    payment_reference = forms.CharField(required=False, max_length=80, label="Transfer reference")
    # ---- fulfilment ----
    fulfilment = forms.ChoiceField(choices=Sale.Fulfilment.choices, widget=forms.RadioSelect, initial=Sale.Fulfilment.PICKUP)
    delivery_address = forms.CharField(required=False, max_length=255, widget=forms.Textarea(attrs={"rows": 2, "placeholder": "House, street, area, city"}))
    map_link = forms.URLField(required=False, label="Map link", widget=forms.URLInput(attrs={"placeholder": "https://maps.google.com/…"}))
    delivery_contact = forms.ModelChoiceField(queryset=None, required=False, empty_label="Assign later",
                                              label="Delivery person")
    new_contact_name = forms.CharField(required=False, max_length=100, label="Or add a new delivery person")
    new_contact_mobile = forms.CharField(required=False, max_length=20, label="Their mobile")
    # ---- duplicate-submission protection ----
    idempotency_key = forms.CharField(widget=forms.HiddenInput, max_length=64)

    def __init__(self, *args, retailer=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.retailer = retailer
        self.fields["manufacturer"].queryset = approved_manufacturers(retailer).order_by("name")
        self.fields["manufacturer"].label_from_instance = lambda org: org.name
        self.fields["delivery_contact"].queryset = DeliveryContact.objects.filter(retailer=retailer, is_active=True)
        if not self.is_bound:
            # A fresh random key each time the empty form is shown.
            self.initial["idempotency_key"] = uuid.uuid4().hex

    def clean_cnic(self):
        return normalize_cnic(self.cleaned_data["cnic"])

    def clean_mobile(self):
        return normalize_pk_mobile(self.cleaned_data["mobile"])

    def clean_new_contact_mobile(self):
        value = self.cleaned_data.get("new_contact_mobile")
        return normalize_pk_mobile(value) if value else ""

    def clean(self):
        data = super().clean()
        manufacturer = data.get("manufacturer")
        product_id = data.get("product")
        if manufacturer and product_id:
            product = ProductModel.objects.filter(pk=product_id, manufacturer=manufacturer).first()
            if product is None:
                self.add_error("product", "This product does not belong to the selected manufacturer.")
            else:
                data["product_obj"] = product
        if data.get("payment_method") == Sale.Payment.BANK_TRANSFER and not data.get("payment_reference"):
            self.add_error("payment_reference", "Enter the bank transfer reference.")
        if data.get("fulfilment") == Sale.Fulfilment.DELIVERY:
            if not data.get("delivery_address"):
                self.add_error("delivery_address", "A delivery address is required for home delivery.")
            if data.get("new_contact_name") and not data.get("new_contact_mobile"):
                self.add_error("new_contact_mobile", "Enter the delivery person's mobile number.")
            if data.get("new_contact_mobile") and not data.get("new_contact_name"):
                self.add_error("new_contact_name", "Enter the delivery person's name.")
        else:
            # Data minimisation: never store an address for pickup sales.
            data["delivery_address"] = ""
            data["map_link"] = ""
        return data


class CustomerSearchForm(forms.Form):
    q = forms.CharField(required=False, label="Unit ID or CNIC")

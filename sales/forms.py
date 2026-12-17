"""
The point-of-sale (POS) form: a cart with one or more products, then the customer.

The cart is built in the browser by static/js/pos.js and sent as a hidden JSON
field `items`:  [{"product": 7, "qty": 2, "price": "18500"}, ...]
Nothing in it is trusted: every line is re-checked here on the server.

Validation that happens here, on the server:
  * each product must be in this retailer's stock, active, and from an APPROVED manufacturer
  * quantity >= 1, price >= 0 (stock is checked again, with a lock, in the service)
  * CNIC must be 13 digits; mobile must be a valid Pakistani number
  * the customer must agree to data sharing for warranty service (consent)
  * address is required only for home delivery
  * a delivery contact can be chosen from saved contacts or added on the spot
"""

import json
import uuid
from decimal import Decimal, InvalidOperation

from django import forms

from accounts.services import approved_manufacturers
from catalog.models import RetailStock
from core.identifiers import normalize_cnic, normalize_pk_mobile
from deliveries.models import DeliveryContact

from .models import Sale


class POSForm(forms.Form):
    # each field = one input + its validation (think Zod schema that also renders HTML)
    # ---- cart (JSON written by pos.js) ----
    items = forms.CharField(widget=forms.HiddenInput, required=False)
    # ---- customer ----
    full_name = forms.CharField(label="Customer name", max_length=150)
    mobile = forms.CharField(label="Mobile number", max_length=20, widget=forms.TextInput(attrs={"placeholder": "0300 1234567", "inputmode": "tel"}))
    email = forms.EmailField(required=False, help_text="Used for the warranty email and as an OTP fallback.")
    cnic = forms.CharField(label="CNIC", max_length=15, widget=forms.TextInput(attrs={"placeholder": "35202-1234567-1", "inputmode": "numeric"}),
                           help_text="Stored only as a secure fingerprint. Never printed.")
    consent = forms.BooleanField(label="The customer agrees that their details are stored for warranty service and that their name is shared with the manufacturer.")
    # ---- payment ----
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
        # dropdown depends on the logged-in shop, so it's filled here
        self.fields["delivery_contact"].queryset = DeliveryContact.objects.filter(retailer=retailer, is_active=True)
        if not self.is_bound:
            # A fresh random key each time the empty form is shown.
            self.initial["idempotency_key"] = uuid.uuid4().hex

    # clean_<field>() runs after the basic checks for that field; return the cleaned value
    def clean_items(self):
        """Turn the cart JSON into [{"product": ProductModel, "qty": int, "price": Decimal}, ...]."""
        try:
            raw = json.loads(self.cleaned_data.get("items") or "[]")
        except ValueError:
            raw = None
        if not isinstance(raw, list) or not raw:
            raise forms.ValidationError("Add at least one product to the cart.")
        # the shop's sellable stock rows, keyed by product id
        approved = approved_manufacturers(self.retailer)
        stock = {s.product_id: s for s in RetailStock.objects.filter(
            retailer=self.retailer, product_id__in=[r.get("product") for r in raw if isinstance(r, dict)],
            product__manufacturer__in=approved, product__is_active=True).select_related("product__manufacturer")}
        items = []
        for row in raw:
            try:
                product_id, qty = int(row["product"]), int(row["qty"])
                price = Decimal(str(row["price"]))
            except (KeyError, TypeError, ValueError, InvalidOperation):
                raise forms.ValidationError("The cart could not be read. Please add the products again.")
            if product_id not in stock:
                raise forms.ValidationError("A product in the cart is not in your stock from an approved manufacturer.")
            if qty < 1 or qty > 50:
                raise forms.ValidationError("Quantity must be between 1 and 50.")
            if price < 0 or price > Decimal("9999999999"):
                raise forms.ValidationError("Enter a valid price for every product.")
            items.append({"product": stock[product_id].product, "qty": qty, "price": price.quantize(Decimal("0.01"))})
        return items

    def clean_cnic(self):
        return normalize_cnic(self.cleaned_data["cnic"])  # '35202-1234567-1' -> '3520212345671'

    def clean_mobile(self):
        return normalize_pk_mobile(self.cleaned_data["mobile"])  # '0300…' -> '+92300…'

    def clean_new_contact_mobile(self):
        value = self.cleaned_data.get("new_contact_mobile")
        return normalize_pk_mobile(value) if value else ""

    # clean() = checks that need more than one field
    def clean(self):
        data = super().clean()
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

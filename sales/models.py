"""
sales app: customers and point-of-sale (POS) registrations.

Models
------
Customer  A buyer, stored PER RETAILER (each retailer manages only its own customers).
          The CNIC is never stored in plain text: only a keyed HMAC digest and the
          last four digits (for display such as "•••••••••5671").
Sale      One sold unit. Each sale gets a random, globally unique 12-digit
          `unit_id` which is printed on the QR sticker and the warranty card.

Two identities (PRD section 04):
  SKU      NOV-FAN-01      shared by all units of a model  -> catalog.ProductModel.sku
  Unit ID  482017395621    unique to ONE sold unit         -> sales.Sale.unit_id
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse

from accounts.models import Organization
from catalog.models import ProductModel
from core.identifiers import group_unit_id, mask_email, mask_phone


class Customer(models.Model):
    """A retailer's customer. One row per (retailer, CNIC)."""

    retailer = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="customers")
    full_name = models.CharField(max_length=150)
    mobile = models.CharField(max_length=16, help_text="International format, e.g. +923001234567")
    email = models.EmailField(blank=True)
    cnic_digest = models.CharField(max_length=64, editable=False, help_text="Keyed HMAC of the 13-digit CNIC")
    cnic_last4 = models.CharField(max_length=4, editable=False)
    # When the customer agreed that their data is shared with the manufacturer for warranty service.
    consent_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["full_name"]
        constraints = [models.UniqueConstraint(fields=["retailer", "cnic_digest"], name="unique_customer_per_retailer")]
        indexes = [models.Index(fields=["cnic_digest"])]

    def __str__(self):
        return f"{self.full_name} (CNIC •••{self.cnic_last4})"

    @property
    def masked_cnic(self):
        """CNIC 35202-1235671-1 is shown as •••••-•••567-1 (only the last four digits)."""
        last4 = self.cnic_last4 or "????"
        return f"•••••-•••{last4[:3]}-{last4[3]}"

    @property
    def masked_mobile(self):
        return mask_phone(self.mobile)

    @property
    def masked_email(self):
        return mask_email(self.email)


class Sale(models.Model):
    """
    One unit sold by a retailer through the POS.

    Created only by sales.services.register_sale(), which runs inside a database
    transaction together with the stock decrement, the warranty and (optionally)
    the delivery. Either everything is saved or nothing is.
    """

    class Payment(models.TextChoices):
        CASH = "cash", "Cash"
        BANK_TRANSFER = "bank_transfer", "Bank transfer"

    class Fulfilment(models.TextChoices):
        PICKUP = "pickup", "Store pickup"
        DELIVERY = "delivery", "Home delivery"

    # Random 12-digit number stored as TEXT (so leading formatting never changes it).
    # unique=True creates a UNIQUE index: the database itself refuses duplicates.
    unit_id = models.CharField("unit ID", max_length=12, unique=True, editable=False)
    retailer = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="sales")
    product = models.ForeignKey(ProductModel, on_delete=models.PROTECT, related_name="sales")
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="sales")
    selling_price = models.DecimalField(max_digits=12, decimal_places=2)
    payment_method = models.CharField(max_length=20, choices=Payment.choices)
    payment_reference = models.CharField(max_length=80, blank=True, help_text="Bank transfer reference, if any")
    fulfilment = models.CharField(max_length=20, choices=Fulfilment.choices)
    # Delivery address is only collected for home delivery (data minimisation).
    delivery_address = models.CharField(max_length=255, blank=True)
    map_link = models.URLField(blank=True)
    sold_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    # A random token placed in the POS form. If the same form is submitted twice
    # (double click, browser refresh) the second submission finds this key and
    # shows the first sale instead of creating another one.
    idempotency_key = models.CharField(max_length=64, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["retailer", "-created_at"]), models.Index(fields=["product", "-created_at"])]
        constraints = [
            models.CheckConstraint(condition=Q(unit_id__regex=r"^[0-9]{12}$"), name="unit_id_is_12_digits"),
            models.CheckConstraint(condition=Q(selling_price__gte=0), name="selling_price_not_negative"),
        ]

    def __str__(self):
        return f"{self.reference} · {self.product.sku} · {self.unit_id}"

    @property
    def reference(self):
        """Human-friendly sale reference shown on receipts, e.g. SAL-000042."""
        return f"SAL-{self.pk:06d}" if self.pk else "SAL-NEW"

    @property
    def grouped_unit_id(self):
        return group_unit_id(self.unit_id)

    @property
    def manufacturer(self):
        return self.product.manufacturer

    @property
    def is_delivery(self):
        return self.fulfilment == self.Fulfilment.DELIVERY

    @property
    def current_delivery(self):
        """Latest delivery attempt for this sale (a sale can have several, but only one open)."""
        return self.deliveries.order_by("-created_at").first()

    @property
    def public_url(self):
        """Permanent public URL encoded in the QR code. Contains ONLY the unit ID."""
        return f"{settings.SITE_URL}{reverse('portal:product', args=[self.unit_id])}"

    def get_absolute_url(self):
        return reverse("sales:detail", args=[self.pk])

"""
sales app: customers and point-of-sale (POS) registrations.

Models
------
Customer  A buyer, stored PER RETAILER (each retailer manages only its own customers).
          The CNIC is never stored in plain text: only a keyed HMAC digest and the
          last four digits (for display such as "•••••••••5671").
Order     One checkout at the POS (the customer's bill). It can hold several
          products and several units of each. Payment, handover and delivery
          belong to the order.
Sale      One sold UNIT inside an order. Each unit gets a random, globally unique
          12-digit `unit_id` which is printed on its own QR sticker and warranty
          card. 3 fans in one bill = 1 Order + 3 Sales + 3 Warranties.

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


class Order(models.Model):
    """
    One POS checkout = one bill for the customer.

    Created only by sales.services.register_order(), in the same database
    transaction as its Sales (units), stock changes, warranties and delivery.
    Totals are stored so the bill never changes if a product price changes later.
    """

    class Payment(models.TextChoices):
        CASH = "cash", "Cash"
        BANK_TRANSFER = "bank_transfer", "Bank transfer"

    class Fulfilment(models.TextChoices):
        PICKUP = "pickup", "Store pickup"
        DELIVERY = "delivery", "Home delivery"

    retailer = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="orders")
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="orders")
    sold_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    payment_method = models.CharField(max_length=20, choices=Payment.choices)
    payment_reference = models.CharField(max_length=80, blank=True)
    fulfilment = models.CharField(max_length=20, choices=Fulfilment.choices)
    delivery_address = models.CharField(max_length=255, blank=True)   # only for home delivery
    map_link = models.URLField(blank=True)
    # totals in PKR, stored at checkout
    total_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)   # what the customer pays
    total_cost = models.DecimalField(max_digits=14, decimal_places=2, default=0)     # what the shop paid the manufacturers
    # Random key from the POS form: a double submit returns this order instead of a new one.
    idempotency_key = models.CharField(max_length=64, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["retailer", "-created_at"])]
        constraints = [models.CheckConstraint(condition=Q(total_amount__gte=0) & Q(total_cost__gte=0),
                                              name="order_totals_not_negative")]

    def __str__(self):
        return f"{self.reference} · {self.customer.full_name}"

    @property
    def reference(self):
        """Bill number shown to the customer, e.g. INV-000042."""
        return f"INV-{self.pk:06d}" if self.pk else "INV-NEW"

    @property
    def profit(self):
        return self.total_amount - self.total_cost

    @property
    def is_delivery(self):
        return self.fulfilment == self.Fulfilment.DELIVERY

    @property
    def unit_count(self):
        return self.sales.count()

    @property
    def current_delivery(self):
        """Latest delivery attempt (only one can be open at a time)."""
        return self.deliveries.order_by("-created_at").first()

    def lines(self):
        """
        The bill grouped by product and price:
        [{"product": p, "qty": 2, "unit_price": 18500, "amount": 37000, "sales": [...]}, ...]
        """
        groups = {}
        for sale in self.sales.select_related("product__manufacturer", "warranty").order_by("id"):
            key = (sale.product_id, sale.selling_price)
            line = groups.setdefault(key, {"product": sale.product, "qty": 0, "unit_price": sale.selling_price,
                                           "unit_cost": sale.unit_cost, "amount": 0, "sales": []})
            line["qty"] += 1
            line["amount"] += sale.selling_price
            line["sales"].append(sale)
        for line in groups.values():
            line["cost"] = line["unit_cost"] * line["qty"]
            line["profit"] = line["amount"] - line["cost"]
        return list(groups.values())

    def get_absolute_url(self):
        return reverse("sales:order", args=[self.pk])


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
    # The bill this unit belongs to (null only for very old rows before orders existed).
    order = models.ForeignKey(Order, on_delete=models.PROTECT, null=True, blank=True, related_name="sales")
    retailer = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="sales")
    product = models.ForeignKey(ProductModel, on_delete=models.PROTECT, related_name="sales")
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="sales")
    selling_price = models.DecimalField(max_digits=12, decimal_places=2)   # what the customer paid for this unit
    # The product's price to retailer at the moment of sale (snapshot), used for profit.
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)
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
    def profit(self):
        """Shop's profit on this unit = selling price - price paid to the manufacturer."""
        return self.selling_price - self.unit_cost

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
        """Deliveries belong to the order (one rider trip for the whole bill)."""
        return self.order.current_delivery if self.order_id else None

    @property
    def public_url(self):
        """Permanent public URL encoded in the QR code. Contains ONLY the unit ID."""
        return f"{settings.SITE_URL}{reverse('portal:product', args=[self.unit_id])}"

    def get_absolute_url(self):
        return reverse("sales:detail", args=[self.pk])

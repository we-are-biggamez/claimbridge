"""
catalog app: what manufacturers sell and how much stock each retailer holds.

Models
------
Category       A manufacturer's own grouping of products (Fans, Air Conditioners...).
ProductModel   A product MODEL identified by its SKU (e.g. NOV-FAN-01). One SKU is shared
               by every physical unit of that model. Individual sold units get their own
               12-digit ID later, in the sales app.
RetailStock    How many units of one product a given retailer has been allocated,
               has sold, and still has available.
StockMovement  Append-only history of every change to a RetailStock row
               (allocation, adjustment, sale) so numbers can always be explained.
"""

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.urls import reverse

from accounts.models import Organization
from core.validators import validate_image_file


class Category(models.Model):
    """Product category owned by one manufacturer. Names are unique per manufacturer."""

    manufacturer = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="categories")
    name = models.CharField(max_length=80)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "categories"
        constraints = [models.UniqueConstraint(fields=["manufacturer", "name"], name="unique_category_per_manufacturer")]

    def __str__(self):
        return self.name


class ProductModel(models.Model):
    """
    A manufacturer's product model (the "catalog item").

    * SKU is unique PER MANUFACTURER, not globally (PRD FR-02): two different
      manufacturers may both use "FAN-01".
    * warranty_months and coverage_terms are the manufacturer's policy. They are
      COPIED into each Warranty when a sale happens (a "snapshot"), so editing the
      product later never changes warranties that were already issued.
    """

    manufacturer = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="products")
    category = models.ForeignKey(Category, on_delete=models.SET_NULL, null=True, blank=True, related_name="products")
    name = models.CharField(max_length=150, help_text="Customer-facing name, e.g. Nova Pedestal Fan")
    model_name = models.CharField(max_length=100, help_text="Model designation, e.g. NPF-18 Breeze")
    sku = models.CharField("SKU", max_length=50, help_text="Shared code for all units of this model")
    barcode = models.CharField(max_length=64, blank=True, help_text="Optional packaging barcode that represents this SKU")
    description = models.TextField(blank=True)
    image = models.ImageField(upload_to="products/", blank=True, validators=[validate_image_file])
    warranty_months = models.PositiveSmallIntegerField(default=12)
    coverage_terms = models.TextField(help_text="What the warranty covers and excludes")
    # Prices set by the manufacturer (PKR):
    #   trade_price  = what the retailer pays the manufacturer for one unit (the retailer's cost)
    #   retail_price = the price the customer should pay in the shop (MRP); pre-filled on the POS
    # Retailer profit per unit = selling price - trade price.
    trade_price = models.DecimalField("price to retailer", max_digits=12, decimal_places=2, default=0,
                                      help_text="What the retailer pays you for one unit")
    retail_price = models.DecimalField("retail price (MRP)", max_digits=12, decimal_places=2, default=0,
                                       help_text="Suggested price to the customer; the shop can give a discount")
    is_active = models.BooleanField(default=True, help_text="Inactive products cannot be allocated or sold")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["manufacturer", "sku"], name="unique_sku_per_manufacturer"),
            models.CheckConstraint(condition=Q(warranty_months__gte=1) & Q(warranty_months__lte=120), name="warranty_months_range"),
            models.CheckConstraint(condition=Q(trade_price__gte=0) & Q(retail_price__gte=0), name="product_prices_not_negative"),
        ]
        indexes = [models.Index(fields=["manufacturer", "barcode"])]

    def __str__(self):
        return f"{self.name} ({self.sku})"

    def save(self, *args, **kwargs):
        # SKUs are stored in upper case so "nov-fan-01" and "NOV-FAN-01" are the same product.
        self.sku = self.sku.strip().upper()
        super().save(*args, **kwargs)

    @property
    def retailer_margin(self):
        """Profit the shop makes per unit when it sells at the retail price."""
        return self.retail_price - self.trade_price

    @property
    def margin_percent(self):
        """Margin as % of the retail price (0 when no price is set)."""
        return round(self.retailer_margin * 100 / self.retail_price, 1) if self.retail_price else 0

    @property
    def image_filename(self):
        """File name of the product photo without the folder, for the upload box."""
        return self.image.name.rsplit("/", 1)[-1] if self.image else ""

    def get_absolute_url(self):
        return reverse("catalog:product_detail", args=[self.pk])


class RetailStock(models.Model):
    """
    Stock of ONE product held by ONE retailer.

    Counters (PRD FR-02 example: allocated 20, sold 1, available 19):
      allocated  total units the manufacturer has supplied (+ adjustments)
      sold       units sold through ClaimBridge POS
      available  units that can still be sold  (= allocated - sold)

    A CHECK constraint guarantees `available` can never go below zero, even if
    two sales happen at the same moment. The sales service additionally locks
    the row (SELECT ... FOR UPDATE) during a sale.
    """

    retailer = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="stock")
    product = models.ForeignKey(ProductModel, on_delete=models.CASCADE, related_name="stock")
    allocated = models.PositiveIntegerField(default=0)
    sold = models.PositiveIntegerField(default=0)
    available = models.IntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["product__name"]
        constraints = [
            models.UniqueConstraint(fields=["retailer", "product"], name="unique_stock_per_retailer_product"),
            models.CheckConstraint(condition=Q(available__gte=0), name="stock_available_not_negative"),
            models.CheckConstraint(condition=Q(available=F("allocated") - F("sold")), name="stock_counters_consistent"),
        ]

    def __str__(self):
        return f"{self.retailer.name} · {self.product.sku}: {self.available} available"

    @property
    def manufacturer(self):
        return self.product.manufacturer


class StockMovement(models.Model):
    """
    One line of stock history. `quantity` is positive when stock is added and
    negative when stock is removed. Rows are never edited or deleted.
    """

    class Kind(models.TextChoices):
        ALLOCATION = "allocation", "Allocation"
        ADJUSTMENT = "adjustment", "Adjustment"
        SALE = "sale", "Sale"

    stock = models.ForeignKey(RetailStock, on_delete=models.CASCADE, related_name="movements")
    kind = models.CharField(max_length=20, choices=Kind.choices, db_index=True)
    quantity = models.IntegerField()
    available_after = models.IntegerField()
    reason = models.CharField(max_length=255, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    sale = models.ForeignKey("sales.Sale", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    # Price to retailer at the moment of the movement (allocations), so the value
    # of supplied stock stays correct even if the product price changes later.
    unit_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.get_kind_display()} {self.quantity:+d} ({self.stock})"

    @property
    def value(self):
        """quantity x unit price (None when no price was recorded)."""
        return None if self.unit_price is None else self.unit_price * abs(self.quantity)

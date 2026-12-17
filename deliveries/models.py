"""
deliveries app: home delivery without a delivery app, and the shared OTP service.

Models
------
DeliveryContact  A delivery person saved by a retailer (name + mobile). No login account.
Delivery         One delivery attempt for an order (all units of one bill travel together). Holds the private link (as a hash),
                 its expiry, and the status Pending -> Assigned -> Delivered/Cancelled.
OTPChallenge     A one-time 6-digit code sent to the customer. Used for two purposes:
                 confirming delivery handover, and unlocking the customer warranty portal.

Why a link AND an OTP? (PRD section 05)
  * The link is a temporary permission for the delivery person to see one job.
  * The OTP proves the CUSTOMER received the product (only the customer gets it).
"""

from django.db import models
from django.db.models import Q
from django.utils import timezone

from accounts.models import Organization
from core.identifiers import mask_phone
from sales.models import Order, Sale


class DeliveryContact(models.Model):
    retailer = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="delivery_contacts")
    name = models.CharField(max_length=100)
    mobile = models.CharField(max_length=16)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["retailer", "mobile"], name="unique_delivery_contact_mobile")]

    def __str__(self):
        return f"{self.name} ({mask_phone(self.mobile)})"


class Delivery(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ASSIGNED = "assigned", "Assigned"
        DELIVERED = "delivered", "Delivered"
        CANCELLED = "cancelled", "Cancelled"

    OPEN_STATUSES = [Status.PENDING, Status.ASSIGNED]

    # One delivery carries every unit of the order; the customer's code activates all their warranties.
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="deliveries")
    contact = models.ForeignKey(DeliveryContact, on_delete=models.PROTECT, null=True, blank=True, related_name="deliveries")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    # Address snapshot (copied from the order; never shown to manufacturers or the public).
    address = models.CharField(max_length=255)
    map_link = models.URLField(blank=True)
    # The private link token itself is NEVER stored: only its SHA-256 digest.
    link_digest = models.CharField(max_length=64, blank=True, db_index=True)
    link_expires_at = models.DateTimeField(null=True, blank=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    delivered_by_name = models.CharField(max_length=100, blank=True, help_text="Contact name at the moment of handover")
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=255, blank=True)
    last_error = models.CharField(max_length=255, blank=True, help_text="Last provider error (no secrets)")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "deliveries"
        constraints = [
            # An order has at most ONE open (pending/assigned) delivery at a time.
            models.UniqueConstraint(fields=["order"], condition=Q(status__in=["pending", "assigned"]),
                                    name="one_open_delivery_per_order"),
        ]

    def __str__(self):
        return f"Delivery #{self.pk} for {self.order.reference} ({self.status})"

    @property
    def is_open(self):
        return self.status in self.OPEN_STATUSES

    @property
    def link_is_usable(self):
        """The delivery person's link works only while assigned and not expired."""
        return (self.status == self.Status.ASSIGNED and bool(self.link_digest)
                and self.link_expires_at is not None and self.link_expires_at > timezone.now())

    @property
    def reference(self):
        return f"DLV-{self.pk:05d}"

    @property
    def summary(self):
        """Short item list for SMS and pages, e.g. 'Nova Pedestal Fan x2, Nova Iron'."""
        return self.order_summary(self.order)

    @staticmethod
    def order_summary(order):
        counts = {}
        for name in order.sales.values_list("product__name", flat=True).order_by("id"):
            counts[name] = counts.get(name, 0) + 1
        return ", ".join(f"{n} x{c}" if c > 1 else n for n, c in counts.items())


class OTPChallenge(models.Model):
    """
    A single one-time code (PRD section 06 "Shared OTP service").

    Stored: an HMAC digest of the code (never the code), expiry time, how many
    wrong attempts were made, and whether it was used. A new code for the same
    target invalidates all older codes.
    """

    class Purpose(models.TextChoices):
        DELIVERY = "delivery", "Delivery handover"
        WARRANTY_ACCESS = "warranty_access", "Warranty portal access"

    class Channel(models.TextChoices):
        SMS = "sms", "SMS"
        EMAIL = "email", "Email"

    purpose = models.CharField(max_length=20, choices=Purpose.choices)
    channel = models.CharField(max_length=10, choices=Channel.choices)
    # Exactly one target per purpose: a delivery, or a sale (for warranty access).
    delivery = models.ForeignKey(Delivery, on_delete=models.CASCADE, null=True, blank=True, related_name="otps")
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, null=True, blank=True, related_name="otps")
    # For portal OTPs: ties the code to the browser session that requested it.
    session_ref = models.CharField(max_length=64, blank=True)
    code_digest = models.CharField(max_length=64)
    sent_to = models.CharField(max_length=120, help_text="Masked destination, e.g. +92 300 ••• 4567")
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    consumed_at = models.DateTimeField(null=True, blank=True)
    invalidated_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(purpose="delivery", delivery__isnull=False, sale__isnull=True)
                           | Q(purpose="warranty_access", sale__isnull=False, delivery__isnull=True)),
                name="otp_target_matches_purpose",
            ),
        ]

    def __str__(self):
        return f"OTP {self.get_purpose_display()} via {self.channel} ({self.created_at:%Y-%m-%d %H:%M})"

    @property
    def is_live(self):
        return self.consumed_at is None and self.invalidated_at is None and self.expires_at > timezone.now()

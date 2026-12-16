"""
warranties app: warranty records and customer claims.

Models
------
Warranty     Exactly one per Sale. Holds a SNAPSHOT of the manufacturer's terms
             taken at the moment of sale, plus start and end dates.
Claim        A customer's warranty claim against one Warranty.
ClaimEvent   Timeline of a claim (submitted, moved to review, resolved...).

Warranty status is CALCULATED from dates instead of being stored, so it can never
become out of date (PRD FR-04):
  Pending  start_date is empty   -> home delivery not yet verified
  Active   today is between start_date and end_date
  Expired  today is after end_date
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from core.dates import warranty_end_date
from core.validators import validate_claim_attachment
from sales.models import Sale


class WarrantyQuerySet(models.QuerySet):
    """Reusable filters, e.g. Warranty.objects.active()."""

    def active(self):
        today = timezone.localdate()
        return self.filter(start_date__isnull=False, end_date__gte=today)

    def pending(self):
        return self.filter(start_date__isnull=True)

    def expired(self):
        return self.filter(end_date__lt=timezone.localdate())


class Warranty(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACTIVE = "active", "Active"
        EXPIRED = "expired", "Expired"

    sale = models.OneToOneField(Sale, on_delete=models.CASCADE, related_name="warranty")
    # ---- snapshot of the product's policy at the time of sale ----
    product_name = models.CharField(max_length=150)
    model_name = models.CharField(max_length=100)
    sku = models.CharField(max_length=50)
    duration_months = models.PositiveSmallIntegerField()
    coverage_terms = models.TextField()
    # ---- coverage period (empty until activated) ----
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    activated_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = WarrantyQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # Start and end dates must be set together, and end must be after start.
            models.CheckConstraint(
                condition=(Q(start_date__isnull=True, end_date__isnull=True)
                           | Q(start_date__isnull=False, end_date__isnull=False, end_date__gte=models.F("start_date"))),
                name="warranty_dates_consistent",
            ),
        ]
        indexes = [models.Index(fields=["end_date"])]

    def __str__(self):
        return f"Warranty {self.sale.unit_id} ({self.status_label})"

    @property
    def status(self):
        if not self.start_date:
            return self.Status.PENDING
        if self.end_date < timezone.localdate():
            return self.Status.EXPIRED
        return self.Status.ACTIVE

    @property
    def status_label(self):
        return self.Status(self.status).label

    @property
    def is_active(self):
        return self.status == self.Status.ACTIVE

    @property
    def days_remaining(self):
        if self.status != self.Status.ACTIVE:
            return 0
        return (self.end_date - timezone.localdate()).days + 1

    @property
    def progress_percent(self):
        """How much of the coverage period has been used (for the progress bar)."""
        if not self.start_date:
            return 0
        total = (self.end_date - self.start_date).days + 1
        used = (timezone.localdate() - self.start_date).days
        return max(0, min(100, round(used * 100 / total)))

    def activate(self, start_date=None):
        """
        Start coverage. Called immediately for store pickup, and only after the
        customer's OTP confirms handover for home delivery. Calling it twice has no effect.
        """
        if self.start_date:
            return False
        self.start_date = start_date or timezone.localdate()
        self.end_date = warranty_end_date(self.start_date, self.duration_months)
        self.activated_at = timezone.now()
        self.save(update_fields=["start_date", "end_date", "activated_at"])
        return True


class Claim(models.Model):
    """
    A simple warranty claim (PRD section 07).

    Lifecycle:  SUBMITTED -> IN_REVIEW -> RESOLVED
                                       -> REJECTED (a reason is required)
    The manufacturer of the product reviews it; the retailer and the verified
    customer can see the status.
    """

    class Status(models.TextChoices):
        SUBMITTED = "submitted", "Submitted"
        IN_REVIEW = "in_review", "In review"
        RESOLVED = "resolved", "Resolved"
        REJECTED = "rejected", "Rejected"

    OPEN_STATUSES = [Status.SUBMITTED, Status.IN_REVIEW]

    # Which status changes a manufacturer may make from each status.
    ALLOWED_TRANSITIONS = {
        Status.SUBMITTED: [Status.IN_REVIEW, Status.RESOLVED, Status.REJECTED],
        Status.IN_REVIEW: [Status.RESOLVED, Status.REJECTED],
        Status.RESOLVED: [],
        Status.REJECTED: [],
    }

    warranty = models.ForeignKey(Warranty, on_delete=models.PROTECT, related_name="claims")
    issue_description = models.TextField()
    attachment = models.FileField(upload_to="claims/%Y/%m/", blank=True, validators=[validate_claim_attachment])
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SUBMITTED, db_index=True)
    resolution_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # At most one open claim per warranty: avoids duplicate submissions for the same fault.
            models.UniqueConstraint(fields=["warranty"], condition=Q(status__in=["submitted", "in_review"]),
                                    name="one_open_claim_per_warranty"),
            models.CheckConstraint(condition=~Q(status="rejected") | ~Q(resolution_note=""), name="rejected_claim_needs_reason"),
        ]

    def __str__(self):
        return f"{self.reference} ({self.get_status_display()})"

    @property
    def reference(self):
        return f"CLM-{self.pk:04d}" if self.pk else "CLM-NEW"

    @property
    def is_open(self):
        return self.status in self.OPEN_STATUSES

    @property
    def sale(self):
        return self.warranty.sale

    def allowed_next_statuses(self):
        return [self.Status(s) for s in self.ALLOWED_TRANSITIONS[self.Status(self.status)]]

    def get_absolute_url(self):
        return reverse("warranties:claim_detail", args=[self.pk])


class ClaimEvent(models.Model):
    """One entry in a claim's history. `actor` is empty when the customer acted."""

    claim = models.ForeignKey(Claim, on_delete=models.CASCADE, related_name="events")
    status = models.CharField(max_length=20, choices=Claim.Status.choices)
    note = models.TextField(blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.claim.reference}: {self.get_status_display()}"

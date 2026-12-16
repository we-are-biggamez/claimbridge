"""
accounts app: who uses ClaimBridge and how businesses are connected.

Models
------
User          A person who can log in (one owner login per business in this MVP).
Organization  A business registered on ClaimBridge, either a MANUFACTURER or a RETAILER.
Partnership   A connection request between one manufacturer and one retailer.
              Manufacturers and retailers have a MANY-TO-MANY relationship, and this
              model is the "through" table that also stores the request status.
"""

from django.conf import settings
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from core.validators import validate_image_file


class UserManager(BaseUserManager):
    """
    Custom manager because our User logs in with an email address instead of a username.
    Django calls create_user()/create_superuser() (e.g. from `manage.py createsuperuser`).
    """

    use_in_migrations = True

    def _create_user(self, email, password, **extra):
        if not email:
            raise ValueError("An email address is required.")
        email = self.normalize_email(email).lower()
        user = self.model(email=email, **extra)
        user.set_password(password)  # set_password() hashes the password; plain text is never stored
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        extra.setdefault("email_verified", True)
        return self._create_user(email, password, **extra)


class User(AbstractUser):
    """
    A login account. We reuse Django's AbstractUser (password hashing, permissions,
    last_login, etc.) but replace the username with a unique email address.
    """

    username = None
    email = models.EmailField("email address", unique=True)
    full_name = models.CharField(max_length=150, blank=True)
    # Accounts must confirm their email address before they can sign in.
    email_verified = models.BooleanField(default=False)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    objects = UserManager()

    def __str__(self):
        return self.email

    @property
    def organization(self):
        """The business this user owns, or None (e.g. for a platform administrator)."""
        return getattr(self, "owned_organization", None)

    @property
    def initials(self):
        source = self.full_name or self.email
        parts = [p for p in source.replace("@", " ").split() if p]
        return "".join(p[0] for p in parts[:2]).upper()


class Organization(models.Model):
    """
    A business on ClaimBridge. The `role` field decides which dashboard the owner sees.

    A business registers under exactly ONE role for this release (PRD section 02).
    """

    class Role(models.TextChoices):
        MANUFACTURER = "manufacturer", "Manufacturer"
        RETAILER = "retailer", "Retailer"

    # OneToOne: one owner login per business in the MVP.
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="owned_organization")
    role = models.CharField(max_length=20, choices=Role.choices, db_index=True)
    name = models.CharField("business name", max_length=150)
    # Retailers register a business name and a (possibly different) store name printed on
    # warranty cards. `name` is what customers see; `legal_name` keeps the registered name.
    legal_name = models.CharField("registered business name", max_length=150, blank=True)
    slug = models.SlugField(max_length=170, unique=True)
    contact_email = models.EmailField()
    phone = models.CharField(max_length=20, help_text="Stored in +92 international format.")
    city = models.CharField(max_length=80, blank=True)
    address = models.CharField(max_length=255, blank=True)
    description = models.TextField(blank=True)
    logo = models.ImageField(upload_to="logos/", blank=True, validators=[validate_image_file])
    # Manufacturers publish support details that appear on warranty cards and public pages.
    support_email = models.EmailField(blank=True)
    support_phone = models.CharField(max_length=20, blank=True)
    website = models.URLField(blank=True)
    # New businesses start inactive: the platform team activates them in Django Admin
    # (PRD: business activation). Admins can also deactivate a business later.
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["role", "is_active", "name"])]

    def __str__(self):
        return f"{self.name} ({self.get_role_display()})"

    def save(self, *args, **kwargs):
        # Build a unique URL-friendly slug from the name the first time we save.
        if not self.slug:
            base = slugify(self.name)[:150] or "business"
            slug, n = base, 2
            while Organization.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base}-{n}"
                n += 1
            self.slug = slug
        super().save(*args, **kwargs)

    @property
    def is_manufacturer(self):
        return self.role == self.Role.MANUFACTURER

    @property
    def is_retailer(self):
        return self.role == self.Role.RETAILER

    @property
    def initials(self):
        return "".join(w[0] for w in self.name.split()[:2]).upper()

    @property
    def public_support_phone(self):
        return self.support_phone or self.phone

    @property
    def public_support_email(self):
        return self.support_email or self.contact_email


class PartnershipQuerySet(models.QuerySet):
    def approved(self):
        return self.filter(status=Partnership.Status.APPROVED)

    def pending(self):
        return self.filter(status=Partnership.Status.PENDING)


class Partnership(models.Model):
    """
    A connection between a manufacturer and a retailer.

    Workflow (PRD FR-01):
      1. Retailer searches active manufacturers and sends a request  -> PENDING
      2. Manufacturer approves or rejects it                         -> APPROVED / REJECTED
      3. Either side may later revoke an approved connection         -> REVOKED
    Only APPROVED partnerships can receive stock allocations or register new sales.
    Revoking does NOT delete history: old sales and warranties stay valid.

    A database constraint stops duplicate PENDING/APPROVED rows for the same pair,
    while still allowing a new request after an old one was rejected or revoked.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        REVOKED = "revoked", "Revoked"

    manufacturer = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="retailer_partnerships",
        limit_choices_to={"role": Organization.Role.MANUFACTURER},
    )
    retailer = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="manufacturer_partnerships",
        limit_choices_to={"role": Organization.Role.RETAILER},
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    message = models.TextField(blank=True, help_text="Optional note from the retailer with the request.")
    response_note = models.TextField(blank=True, help_text="Reason given when rejecting or revoking.")
    requested_at = models.DateTimeField(auto_now_add=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    objects = PartnershipQuerySet.as_manager()

    class Meta:
        ordering = ["-requested_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["manufacturer", "retailer"],
                condition=Q(status__in=["pending", "approved"]),
                name="unique_open_partnership",
            ),
        ]

    def __str__(self):
        return f"{self.retailer.name} ↔ {self.manufacturer.name} ({self.status})"

    def mark(self, status, note=""):
        """Change status and remember when the manufacturer/retailer responded."""
        self.status = status
        self.response_note = note
        self.responded_at = timezone.now()
        self.save(update_fields=["status", "response_note", "responded_at"])

    def get_absolute_url(self):
        return reverse("accounts:partner_detail", args=[self.pk])


def is_approved_partner(manufacturer, retailer) -> bool:
    """True when the two organizations currently have an APPROVED partnership."""
    return Partnership.objects.approved().filter(manufacturer=manufacturer, retailer=retailer).exists()

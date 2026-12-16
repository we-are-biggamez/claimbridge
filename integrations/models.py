"""
integrations app: retailer-owned messaging accounts (PRD FR-07).

Each retailer brings its OWN Veevo Tech SMS account and its OWN SMTP email
server. Secrets (API key, SMTP password) are encrypted before being saved,
using core.crypto (Fernet). The template only ever shows a masked version.

Models
------
RetailerMessagingSettings  One row per retailer with SMS and SMTP settings.
MessageAttempt             Log of every SMS/email ClaimBridge tried to send
                           (status and provider message only, never secrets).
"""

from django.db import models

from accounts.models import Organization
from core.crypto import decrypt_secret, encrypt_secret, mask_secret


class RetailerMessagingSettings(models.Model):
    retailer = models.OneToOneField(Organization, on_delete=models.CASCADE, related_name="messaging")
    # ---- Veevo Tech SMS ----
    sms_api_key_encrypted = models.TextField(blank=True)
    sms_sender_id = models.CharField(max_length=32, blank=True, help_text="Approved sender ID/mask, if your account has one")
    # ---- SMTP email ----
    smtp_host = models.CharField(max_length=255, blank=True)
    smtp_port = models.PositiveIntegerField(default=587)
    smtp_username = models.CharField(max_length=255, blank=True)
    smtp_password_encrypted = models.TextField(blank=True)
    smtp_from_email = models.EmailField(blank=True)
    send_warranty_email = models.BooleanField(default=True, help_text="Email the warranty confirmation to customers")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "retailer messaging settings"
        verbose_name_plural = "retailer messaging settings"

    def __str__(self):
        return f"Messaging settings for {self.retailer.name}"

    # --- helpers that hide the encryption from the rest of the code ---
    def set_sms_api_key(self, value):
        self.sms_api_key_encrypted = encrypt_secret(value)

    def get_sms_api_key(self):
        return decrypt_secret(self.sms_api_key_encrypted)

    def set_smtp_password(self, value):
        self.smtp_password_encrypted = encrypt_secret(value)

    def get_smtp_password(self):
        return decrypt_secret(self.smtp_password_encrypted)

    @property
    def masked_sms_api_key(self):
        return mask_secret(self.get_sms_api_key())

    @property
    def sms_configured(self):
        return bool(self.sms_api_key_encrypted)

    @property
    def email_configured(self):
        return bool(self.smtp_host and self.smtp_from_email and self.smtp_username and self.smtp_password_encrypted)


class MessageAttempt(models.Model):
    """
    A log entry for one outgoing SMS or email.

    `body` is filled ONLY in simulate mode (local development) so the developer
    outbox can show it. In live mode the body is never stored because it can
    contain OTP codes and private delivery links.
    """

    class Purpose(models.TextChoices):
        DELIVERY_LINK = "delivery_link", "Delivery invitation"
        DELIVERY_OTP = "delivery_otp", "Delivery OTP"
        PORTAL_OTP = "portal_otp", "Warranty access OTP"
        WARRANTY_EMAIL = "warranty_email", "Warranty confirmation"
        TEST = "test", "Test message"

    class Status(models.TextChoices):
        SENT = "sent", "Sent"
        SIMULATED = "simulated", "Simulated"
        FAILED = "failed", "Failed"

    retailer = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="message_attempts")
    purpose = models.CharField(max_length=30, choices=Purpose.choices)
    channel = models.CharField(max_length=10, choices=[("sms", "SMS"), ("email", "Email")])
    recipient_masked = models.CharField(max_length=120)
    status = models.CharField(max_length=20, choices=Status.choices)
    provider_message = models.CharField(max_length=255, blank=True, help_text="Safe provider response or error")
    body = models.TextField(blank=True, help_text="Simulate mode only")
    recipient_full = models.CharField(max_length=120, blank=True, help_text="Simulate mode only")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_purpose_display()} {self.channel} → {self.recipient_masked} ({self.status})"

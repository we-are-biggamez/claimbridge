"""
Sending SMS and email with the RETAILER's own accounts.

Every function returns a SendResult(ok, error) instead of raising, so callers
can keep a delivery "Pending" and show the error when sending fails
(PRD FR-05: "if unavailable, keep the delivery pending and visible for retry").

Two modes (settings.MESSAGING_MODE):
  simulate  Nothing leaves the computer. The message is saved in MessageAttempt
            with its body so it can be read in the Developer Outbox page.
            The retailer must still have saved SMS/SMTP settings, so the
            "not configured" error path behaves exactly like production.
  live      Real HTTP request to Veevo Tech and real SMTP connection.
"""

import logging
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.mail import EmailMessage, get_connection

from core.identifiers import mask_email, mask_phone

from .models import MessageAttempt, RetailerMessagingSettings

log = logging.getLogger("claimbridge.messaging")


@dataclass
class SendResult:
    ok: bool
    error: str = ""


def get_settings(retailer) -> RetailerMessagingSettings:
    """Return (and create on first use) the retailer's messaging settings row."""
    obj, _ = RetailerMessagingSettings.objects.get_or_create(retailer=retailer)
    return obj


def _record(retailer, purpose, channel, recipient, status, provider_message="", body=""):
    # store a masked recipient; full text only kept in simulate mode (for the dev outbox)
    masked = mask_phone(recipient) if channel == "sms" else mask_email(recipient)
    simulate = status == MessageAttempt.Status.SIMULATED
    MessageAttempt.objects.create(
        retailer=retailer, purpose=purpose, channel=channel, recipient_masked=masked, status=status,
        provider_message=provider_message[:255],
        body=body if simulate else "", recipient_full=recipient if simulate else "",
    )
    # Logs contain only the masked recipient and the outcome, never the message text.
    log.info("%s %s to %s: %s %s", channel, purpose, masked, status, provider_message[:80])


def send_sms(retailer, to_number: str, text: str, purpose: str) -> SendResult:
    """
    Send one SMS through the retailer's Veevo Tech account.

    Veevo Tech's API is a server-side POST with the API key ("hash"), receiver
    number, optional sender ID and the message text. A successful response
    only means the provider accepted the message, not that a product was handed over.
    """
    cfg = get_settings(retailer)
    if not cfg.sms_configured:  # shop hasn't added its Veevo Tech key
        _record(retailer, purpose, "sms", to_number, MessageAttempt.Status.FAILED, "SMS is not configured")
        return SendResult(False, "SMS is not configured. Add your Veevo Tech API key in Settings → Integrations.")

    if settings.MESSAGING_MODE != "live":  # simulate: save it, don't send
        _record(retailer, purpose, "sms", to_number, MessageAttempt.Status.SIMULATED, "Simulated (local mode)", text)
        return SendResult(True)

    payload = {  # Veevo Tech form fields
        "hash": cfg.get_sms_api_key(),  # decrypted only right here
        "receivernum": to_number,
        "sendernum": cfg.sms_sender_id or "Default",
        "textmessage": text,
    }
    try:
        response = requests.post(settings.VEEVO_SMS_URL, data=payload, timeout=15)  # like axios.post
        data = {}
        try:
            data = response.json()
        except ValueError:
            pass
        status = str(data.get("STATUS", "")).upper()
        if response.ok and status in {"SUCCESSFUL", "SUCCESS", "OK"}:  # provider accepted it
            _record(retailer, purpose, "sms", to_number, MessageAttempt.Status.SENT, str(data.get("MESSAGE_ID", "accepted")))
            return SendResult(True)
        reason = str(data.get("ERROR_DESCRIPTION") or data.get("MESSAGE") or f"HTTP {response.status_code}")
        _record(retailer, purpose, "sms", to_number, MessageAttempt.Status.FAILED, reason)
        return SendResult(False, f"SMS provider error: {reason}")
    except requests.RequestException as exc:  # timeout / no network
        _record(retailer, purpose, "sms", to_number, MessageAttempt.Status.FAILED, exc.__class__.__name__)
        return SendResult(False, "Could not reach the SMS provider. Please try again.")


def send_email(retailer, to_email: str, subject: str, body: str, purpose: str, attachments=None) -> SendResult:
    """
    Send an email through the retailer's own SMTP server using TLS.

    `attachments` is a list of (filename, bytes, mimetype) tuples, e.g. the warranty card PDF.
    """
    cfg = get_settings(retailer)
    if not to_email:
        return SendResult(False, "No email address is registered for this customer.")
    if not cfg.email_configured:
        _record(retailer, purpose, "email", to_email, MessageAttempt.Status.FAILED, "Email is not configured")
        return SendResult(False, "Email is not configured. Add your SMTP details in Settings → Integrations.")

    if settings.MESSAGING_MODE != "live":
        names = ", ".join(a[0] for a in (attachments or []))
        _record(retailer, purpose, "email", to_email, MessageAttempt.Status.SIMULATED, "Simulated (local mode)",
                f"Subject: {subject}\n\n{body}" + (f"\n\n[Attachments: {names}]" if names else ""))
        return SendResult(True)

    if cfg.smtp_port not in settings.ALLOWED_SMTP_PORTS:
        return SendResult(False, "SMTP port must be 587 (STARTTLS) or 465 (SSL).")
    try:
        # SMTP connection with the shop's own server and password
        connection = get_connection(
            "django.core.mail.backends.smtp.EmailBackend",
            host=cfg.smtp_host, port=cfg.smtp_port, username=cfg.smtp_username,
            password=cfg.get_smtp_password(), use_tls=cfg.smtp_port == 587, use_ssl=cfg.smtp_port == 465,
            timeout=15, fail_silently=False,
        )
        message = EmailMessage(subject, body, f"{retailer.name} <{cfg.smtp_from_email}>", [to_email], connection=connection)
        for name, content, mimetype in attachments or []:  # e.g. warranty card PDF
            message.attach(name, content, mimetype)
        message.send()
        _record(retailer, purpose, "email", to_email, MessageAttempt.Status.SENT, "accepted")
        return SendResult(True)
    except Exception as exc:  # smtplib raises many different exception types
        _record(retailer, purpose, "email", to_email, MessageAttempt.Status.FAILED, exc.__class__.__name__)
        return SendResult(False, "The email server refused the message. Check your SMTP settings.")

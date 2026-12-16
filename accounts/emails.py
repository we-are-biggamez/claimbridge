"""
Platform emails about manufacturer <-> retailer connections.

They are sent from DEFAULT_FROM_EMAIL (the ClaimBridge mailbox in .env), after
the database change is saved (transaction.on_commit), so nobody is told about a
request that was rolled back. A mail server problem is logged and never stops
the request itself: the in-app bell and the partner pages still show it.
"""

import logging
import smtplib

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.urls import reverse

logger = logging.getLogger(__name__)


def _address(org):
    """The business's contact email, or the owner's login email."""
    return org.contact_email or org.owner.email


def _send(to, subject, body):
    def deliver():
        try:
            send_mail(subject, body + "\n\nClaimBridge", settings.DEFAULT_FROM_EMAIL, [to])
        except (OSError, smtplib.SMTPException):
            logger.exception("Connection email to %s could not be sent (check EMAIL_* settings)", to)
    transaction.on_commit(deliver)


def request_received(partnership):
    """To the manufacturer: a retailer asked to sell its products."""
    retailer, manufacturer = partnership.retailer, partnership.manufacturer
    link = f"{settings.SITE_URL}{reverse('accounts:partner_detail', args=[partnership.pk])}"
    message = f'\n\nTheir message:\n"{partnership.message}"' if partnership.message else ""
    _send(_address(manufacturer), f"New retailer request from {retailer.name}",
          f"Hello {manufacturer.name},\n\n{retailer.name} ({retailer.city or 'city not given'}) wants to sell "
          f"your products on ClaimBridge.{message}\n\nReview the request: {link}")


def request_answered(partnership):
    """To the retailer: the manufacturer approved or rejected the request."""
    retailer, manufacturer = partnership.retailer, partnership.manufacturer
    link = f"{settings.SITE_URL}{reverse('accounts:connection_list')}"
    approved = partnership.status == partnership.Status.APPROVED
    note = f'\n\nNote from {manufacturer.name}:\n"{partnership.response_note}"' if partnership.response_note else ""
    if approved:
        subject = f"{manufacturer.name} approved your connection"
        text = (f"{manufacturer.name} approved {retailer.name} as a retail partner. Once they allocate stock "
                "to you, their products appear in your Point of sale.")
    else:
        subject = f"{manufacturer.name} declined your connection request"
        text = f"{manufacturer.name} did not approve the connection request from {retailer.name}."
    _send(_address(retailer), subject, f"Hello {retailer.name},\n\n{text}{note}\n\nYour connections: {link}")


def connection_revoked(partnership, by_org):
    """To the other side: an approved connection was ended."""
    other = partnership.retailer if by_org.pk == partnership.manufacturer_id else partnership.manufacturer
    note = f'\n\nReason given:\n"{partnership.response_note}"' if partnership.response_note else ""
    _send(_address(other), f"{by_org.name} ended your ClaimBridge connection",
          f"Hello {other.name},\n\n{by_org.name} ended the connection between {partnership.retailer.name} and "
          f"{partnership.manufacturer.name}. New sales of these products can no longer be registered; existing "
          f"warranties are not affected.{note}")

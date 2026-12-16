"""
Business logic for home deliveries (PRD FR-05).

Flow
----
1. dispatch()          Retailer picks a saved delivery contact. A new random link
                       token is created; only its SHA-256 digest is stored. The
                       link is sent to the delivery person by SMS. Any older link
                       for this delivery stops working because its digest is replaced.
2. find_by_token()     Delivery person opens /d/<token>/. We hash the token and look
                       up the delivery. Expired, revoked or finished links fail.
3. send_handover_otp() On arrival, a 6-digit code goes to the CUSTOMER (SMS, or email fallback).
4. confirm_handover()  The agent types the code. If correct: Delivered, warranty starts.
5. cancel()            Retailer cancels; link and codes stop working. The sale stays.
"""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from core.crypto import new_url_token, token_digest
from core.identifiers import mask_email, mask_phone
from integrations.services import SendResult, send_email, send_sms

from . import otp
from .models import Delivery, OTPChallenge


class DeliveryError(Exception):
    """Raised for business-rule violations (shown to the user as an error message)."""


def dispatch(delivery: Delivery, contact) -> SendResult:
    """
    Assign (or re-assign / resend) a delivery to a contact and SMS them a private link.

    On failure the delivery stays PENDING with `last_error` filled, so the retailer
    sees it in the list and can retry (PRD: "keep the delivery pending and visible for retry").
    """
    if not delivery.is_open:
        raise DeliveryError("Only pending or assigned deliveries can be dispatched.")
    if contact.retailer_id != delivery.sale.retailer_id:
        raise DeliveryError("This delivery contact belongs to another retailer.")

    token = new_url_token()
    link = f"{settings.SITE_URL}{reverse('delivery_agent', args=[token])}"
    sale = delivery.sale
    # The SMS deliberately omits the customer address and CNIC (PRD FR-07).
    text = (f"{sale.retailer.name}: delivery job for {sale.product.name} ({sale.grouped_unit_id}). "
            f"Open your private link: {link} . Link expires in {settings.DELIVERY_LINK_HOURS} hours.")

    # Old links and codes become invalid immediately, even before sending.
    otp.invalidate_all(OTPChallenge.Purpose.DELIVERY, delivery)
    delivery.contact = contact
    delivery.link_digest = token_digest(token)
    delivery.link_expires_at = timezone.now() + timedelta(hours=settings.DELIVERY_LINK_HOURS)

    result = send_sms(sale.retailer, contact.mobile, text, purpose="delivery_link")
    if result.ok:
        delivery.status = Delivery.Status.ASSIGNED
        delivery.dispatched_at = timezone.now()
        delivery.last_error = ""
    else:
        delivery.status = Delivery.Status.PENDING
        delivery.link_digest = ""          # a link that was never delivered must not work
        delivery.link_expires_at = None
        delivery.last_error = result.error[:255]
    delivery.save()
    return result


def find_by_token(token: str):
    """Return the delivery for a link token, or None. Used by the public delivery page."""
    if not token or len(token) > 100:
        return None
    return (Delivery.objects.select_related("sale__product__manufacturer", "sale__retailer", "sale__customer", "contact")
            .filter(link_digest=token_digest(token)).first())


def send_handover_otp(delivery: Delivery, channel: str, ip: str):
    """Send a handover code to the customer's registered mobile (or email fallback)."""
    customer = delivery.sale.customer
    retailer = delivery.sale.retailer
    if channel == OTPChallenge.Channel.EMAIL:
        if not customer.email:
            return otp.OTPResult(False, "No email address was registered for this customer.")
        destination = mask_email(customer.email)

        def sender(code):
            return send_email(retailer, customer.email, f"{retailer.name}: your delivery code",
                              f"Your ClaimBridge delivery confirmation code is {code}. "
                              f"Share it with the delivery person ONLY after you receive {delivery.sale.product.name}. "
                              f"It expires in 5 minutes.", purpose="delivery_otp")
    else:
        destination = mask_phone(customer.mobile)

        def sender(code):
            return send_sms(retailer, customer.mobile,
                            f"Your {retailer.name} delivery code is {code}. Share it only after you receive "
                            f"{delivery.sale.product.name}. Valid 5 minutes.", purpose="delivery_otp")

    return otp.issue(OTPChallenge.Purpose.DELIVERY, delivery, channel, destination, sender, ip)


def confirm_handover(delivery_id: int, code: str, ip: str):
    """
    Verify the customer's code and mark the delivery as DELIVERED.

    Everything happens in ONE transaction with the delivery row locked:
    two agents (or two taps) submitting at the same time cannot both succeed,
    and the warranty is activated together with the delivery status.
    """
    with transaction.atomic():
        delivery = Delivery.objects.select_for_update().get(pk=delivery_id)
        if not delivery.link_is_usable:
            return otp.OTPResult(False, "This delivery link is no longer active.")
        result = otp.verify(OTPChallenge.Purpose.DELIVERY, delivery, code, ip)
        if not result.ok:
            return result
        delivery.status = Delivery.Status.DELIVERED
        delivery.delivered_at = timezone.now()
        delivery.delivered_by_name = delivery.contact.name if delivery.contact else ""
        # The link digest is kept so the delivery person still sees a "Delivered" page,
        # but link_is_usable is now False, so no action can be taken with it any more.
        delivery.last_error = ""
        delivery.save()
        # Home delivery: coverage starts on the day of verified handover (PRD FR-04).
        delivery.sale.warranty.activate(timezone.localdate())
    return result


def cancel(delivery: Delivery, reason: str):
    """Cancel without handover. Stock is NOT restored automatically (PRD FR-05)."""
    if not delivery.is_open:
        raise DeliveryError("Only pending or assigned deliveries can be cancelled.")
    otp.invalidate_all(OTPChallenge.Purpose.DELIVERY, delivery)
    delivery.status = Delivery.Status.CANCELLED
    delivery.cancelled_at = timezone.now()
    delivery.cancel_reason = reason[:255]
    # Keep the digest so an old link shows "cancelled" instead of "not found"; it can no longer be used.
    delivery.save()


def create_new_delivery(sale, address=None, map_link=None) -> Delivery:
    """Arrange a new delivery for a sale whose previous delivery was cancelled."""
    if not sale.is_delivery:
        raise DeliveryError("This sale was a store pickup.")
    if sale.deliveries.filter(status__in=Delivery.OPEN_STATUSES).exists():
        raise DeliveryError("This sale already has an open delivery.")
    if sale.deliveries.filter(status=Delivery.Status.DELIVERED).exists():
        raise DeliveryError("This sale has already been delivered.")
    return Delivery.objects.create(sale=sale, address=address or sale.delivery_address,
                                   map_link=map_link if map_link is not None else sale.map_link)

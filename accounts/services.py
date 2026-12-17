"""
Manufacturer ↔ retailer connection workflow (PRD FR-01).

    retailer.request  ->  PENDING  --approve-->  APPROVED  --revoke-->  REVOKED
                                   --reject--->  REJECTED
    retailer may also withdraw its own PENDING request (-> REJECTED with a note).

The database constraint `unique_open_partnership` is the final safety net against
duplicate pending/approved requests; these functions check first so the user
gets a friendly message.
"""

from django.db import IntegrityError, transaction

from . import emails
from .models import Organization, Partnership


class PartnershipError(Exception):
    pass


def request_partnership(retailer, manufacturer, message=""):
    if not retailer.is_retailer or not manufacturer.is_manufacturer:
        raise PartnershipError("Connections are only between a retailer and a manufacturer.")
    if not manufacturer.is_active:
        raise PartnershipError("This manufacturer is not active on ClaimBridge.")
    # already asked or already partners?
    open_q = Partnership.objects.filter(retailer=retailer, manufacturer=manufacturer,
                                        status__in=[Partnership.Status.PENDING, Partnership.Status.APPROVED])
    if open_q.exists():
        raise PartnershipError("You already have a pending or approved connection with this manufacturer.")
    try:
        with transaction.atomic():
            partnership = Partnership.objects.create(retailer=retailer, manufacturer=manufacturer, message=message[:1000])
            emails.request_received(partnership)   # sent once the request is saved
            return partnership
    except IntegrityError:
        raise PartnershipError("You already have a pending or approved connection with this manufacturer.")


def respond(partnership, manufacturer, approve: bool, note=""):
    if partnership.manufacturer_id != manufacturer.pk:
        raise PartnershipError("This request was not sent to your business.")
    if partnership.status != Partnership.Status.PENDING:
        raise PartnershipError("Only pending requests can be approved or rejected.")
    partnership.mark(Partnership.Status.APPROVED if approve else Partnership.Status.REJECTED, note)  # sets status + timestamp
    emails.request_answered(partnership)
    return partnership


def revoke(partnership, organization, note=""):
    """Either side may end an approved connection. History is kept."""
    if organization.pk not in (partnership.manufacturer_id, partnership.retailer_id):
        raise PartnershipError("You are not part of this connection.")
    if partnership.status != Partnership.Status.APPROVED:
        raise PartnershipError("Only approved connections can be revoked.")
    partnership.mark(Partnership.Status.REVOKED, note)
    emails.connection_revoked(partnership, organization)
    return partnership


def withdraw(partnership, retailer):
    if partnership.retailer_id != retailer.pk or partnership.status != Partnership.Status.PENDING:
        raise PartnershipError("Only your own pending requests can be withdrawn.")
    partnership.mark(Partnership.Status.REJECTED, "Withdrawn by retailer")
    return partnership


def approved_manufacturers(retailer):
    # manufacturers this shop may sell for (used in POS, stock, etc.)
    return Organization.objects.filter(retailer_partnerships__retailer=retailer,
                                       retailer_partnerships__status=Partnership.Status.APPROVED).distinct()


def approved_retailers(manufacturer):
    # shops this manufacturer may allocate stock to
    return Organization.objects.filter(manufacturer_partnerships__manufacturer=manufacturer,
                                       manufacturer_partnerships__status=Partnership.Status.APPROVED).distinct()

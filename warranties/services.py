"""
Claim processing (PRD section 07 "Simple warranty claim").

submit_claim()        verified customer reports a problem on an ACTIVE warranty
update_claim_status() manufacturer moves the claim forward; rejection needs a reason
"""

from django.db import IntegrityError, transaction

from .models import Claim, ClaimEvent


class ClaimError(Exception):
    pass


def submit_claim(warranty, issue_description, attachment=None):
    if not warranty.is_active:
        raise ClaimError("Claims can only be submitted while the warranty is active.")
    if warranty.claims.filter(status__in=Claim.OPEN_STATUSES).exists():
        raise ClaimError("There is already an open claim for this product. You can track it below.")
    try:
        with transaction.atomic():
            claim = Claim.objects.create(warranty=warranty, issue_description=issue_description.strip(),
                                         attachment=attachment or "")
            ClaimEvent.objects.create(claim=claim, status=Claim.Status.SUBMITTED, note="Claim submitted by customer")
    except IntegrityError:
        raise ClaimError("There is already an open claim for this product.")
    return claim


def update_claim_status(claim, manufacturer, new_status, note, user):
    if claim.warranty.sale.product.manufacturer_id != manufacturer.pk:
        raise ClaimError("This claim is not for one of your products.")
    if new_status not in claim.ALLOWED_TRANSITIONS[claim.status]:
        raise ClaimError(f"A {claim.get_status_display().lower()} claim cannot be moved to that status.")
    if new_status == Claim.Status.REJECTED and not note.strip():
        raise ClaimError("Please give a reason for rejecting the claim.")
    with transaction.atomic():
        claim.status = new_status
        if new_status in (Claim.Status.RESOLVED, Claim.Status.REJECTED):
            claim.resolution_note = note.strip()
        claim.save(update_fields=["status", "resolution_note", "updated_at"])
        ClaimEvent.objects.create(claim=claim, status=new_status, note=note.strip(), actor=user)
    return claim

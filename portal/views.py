"""
Customer warranty portal (PRD FR-06). Customers have NO account.

Public level (anyone who scans the QR or types the ID):
    /lookup/                 enter a 12-digit product ID
    /p/<unit_id>/            product, manufacturer and retailer support details only

Private level (only the verified customer):
    /p/<unit_id>/verify/     step 1: enter the CNIC registered at purchase
    /p/<unit_id>/code/       step 2: enter the OTP sent to the registered mobile/email
    /p/<unit_id>/warranty/   warranty status, card download, delivery status, claims
    /p/<unit_id>/claim/      submit a claim

Security design ("CNIC alone is not authentication"):
  * product ID + matching CNIC + OTP are all required;
  * attempts are rate-limited per IP and per product, and errors are generic so
    the page never confirms whether a CNIC is right;
  * after the OTP, access is stored in the SERVER-SIDE session for 30 minutes and
    only for that one product ID.
"""

import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from core import ratelimit
from core.crypto import constant_time_equals
from core.identifiers import cnic_digest, mask_email, mask_phone, normalize_cnic
from deliveries import otp
from deliveries.models import OTPChallenge
from integrations.services import send_email, send_sms
from sales.models import Sale
from warranties import documents
from warranties.forms import ClaimForm
from warranties.models import Claim
from warranties.services import ClaimError, submit_claim

from .forms import CNICForm, LookupForm

SESSION_ACCESS = "portal_access"     # {unit_id: expiry timestamp}
SESSION_PENDING = "portal_pending"   # {unit_id: True} after a correct CNIC, before the OTP
SESSION_REF = "portal_ref"           # random value binding OTPs to this browser session


def _sale_or_404(unit_id):
    if not (unit_id.isdigit() and len(unit_id) == 12):
        raise Http404
    return get_object_or_404(Sale.objects.select_related("product__manufacturer", "product__category", "retailer",
                                                         "customer", "warranty"), unit_id=unit_id)


def _session_ref(request):
    if SESSION_REF not in request.session:
        request.session[SESSION_REF] = secrets.token_hex(16)
    return request.session[SESSION_REF]


def has_access(request, unit_id) -> bool:
    """True if this browser verified CNIC + OTP for this product in the last 30 minutes."""
    # session stores {unit_id: expiry timestamp}
    expiry = request.session.get(SESSION_ACCESS, {}).get(unit_id)
    return bool(expiry and expiry > timezone.now().timestamp())


def _grant_access(request, unit_id):
    access = request.session.get(SESSION_ACCESS, {})
    access[unit_id] = (timezone.now() + timedelta(minutes=settings.PORTAL_SESSION_MINUTES)).timestamp()  # now + 30 min
    request.session[SESSION_ACCESS] = access
    pending = request.session.get(SESSION_PENDING, {})
    pending.pop(unit_id, None)  # CNIC step no longer needed
    request.session[SESSION_PENDING] = pending
    request.session.cycle_key()   # new session ID after "logging in" (prevents session fixation)


# ---------------------------------------------------------------------------
# Public pages
# ---------------------------------------------------------------------------
def lookup(request):
    form = LookupForm(request.GET or None)  # GET form: ?unit_id=...
    not_found = False
    if request.GET and form.is_valid():
        ip_key = f"lookup-ip:{ratelimit.client_ip(request)}"
        if ratelimit.is_limited(ip_key, 40):  # max 40 lookups / 10 min per IP
            form.add_error("unit_id", "Too many lookups. Please try again in a few minutes.")
        else:
            ratelimit.hit(ip_key, 600)
            unit_id = form.cleaned_data["unit_id"]
            if Sale.objects.filter(unit_id=unit_id).exists():
                return redirect("portal:product", unit_id=unit_id)
            not_found = True
    return render(request, "portal/lookup.html", {"form": form, "not_found": not_found})


def product(request, unit_id):
    """What anybody scanning the QR sees: no personal data, no documents."""
    sale = _sale_or_404(unit_id)  # bad / unknown ID -> 404
    return render(request, "portal/product.html", {"sale": sale, "verified": has_access(request, unit_id)})


# ---------------------------------------------------------------------------
# Verification: CNIC, then OTP
# ---------------------------------------------------------------------------
@never_cache
def verify(request, unit_id):
    sale = _sale_or_404(unit_id)
    if has_access(request, unit_id):  # already verified -> skip ahead
        return redirect("portal:warranty", unit_id=unit_id)
    form = CNICForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        ip = ratelimit.client_ip(request)
        ip_key, target_key = f"cnic-ip:{ip}", f"cnic-target:{unit_id}"
        # limit per IP and per product, so nobody can brute-force a CNIC
        if ratelimit.is_limited(ip_key, 10) or ratelimit.is_limited(target_key, 5):
            form.add_error(None, "Too many attempts. Please try again in 30 minutes.")
        else:
            try:
                # hash what they typed and compare with the stored hash
                ok = constant_time_equals(cnic_digest(normalize_cnic(form.cleaned_data["cnic"])), sale.customer.cnic_digest)
            except Exception:
                ok = False
            if not ok:
                ratelimit.hit(ip_key, 1800)
                ratelimit.hit(target_key, 1800)
                # Generic error: do not reveal anything about the stored CNIC.
                form.add_error(None, "We couldn't verify these details. Check the CNIC used at purchase.")
            else:  # CNIC correct -> remember that and send the OTP
                pending = request.session.get(SESSION_PENDING, {})
                pending[unit_id] = True
                request.session[SESSION_PENDING] = pending
                result = _send_portal_otp(request, sale, form.cleaned_data["channel"])
                if result.ok:
                    return redirect("portal:code", unit_id=unit_id)
                form.add_error(None, result.error)
    return render(request, "portal/verify.html", {"sale": sale, "form": form, "has_email": bool(sale.customer.email)})


def _send_portal_otp(request, sale, channel):
    # send the code by email if asked and available, otherwise SMS
    customer, retailer = sale.customer, sale.retailer
    if channel == "email" and customer.email:
        destination = mask_email(customer.email)

        def sender(code):  # otp.issue() calls this with the fresh code
            return send_email(retailer, customer.email, "Your ClaimBridge verification code",
                              f"Your code to open the warranty for {sale.product.name} ({sale.grouped_unit_id}) is {code}. "
                              f"It expires in 5 minutes. If you did not request it, ignore this email.", purpose="portal_otp")
    else:
        channel = "sms"
        destination = mask_phone(customer.mobile)

        def sender(code):
            return send_sms(retailer, customer.mobile,
                            f"ClaimBridge code {code} to view your {sale.product.name} warranty. Valid 5 minutes. Do not share.",
                            purpose="portal_otp")
    return otp.issue(OTPChallenge.Purpose.WARRANTY_ACCESS, sale, channel, destination, sender,
                     ratelimit.client_ip(request), session_ref=_session_ref(request))


@never_cache
def code(request, unit_id):
    sale = _sale_or_404(unit_id)
    if has_access(request, unit_id):
        return redirect("portal:warranty", unit_id=unit_id)
    if not request.session.get(SESSION_PENDING, {}).get(unit_id):  # must pass the CNIC step first
        return redirect("portal:verify", unit_id=unit_id)

    error = None
    ref = _session_ref(request)
    if request.method == "POST":
        action = request.POST.get("action", "verify")
        if action in ("resend", "email"):  # resend by SMS, or switch to email
            result = _send_portal_otp(request, sale, "email" if action == "email" else "sms")
            if result.ok:
                messages.success(request, f"A new code was sent to {result.challenge.sent_to}.")
            else:
                messages.error(request, result.error)
            return redirect("portal:code", unit_id=unit_id)
        from django.db import transaction
        with transaction.atomic():
            result = otp.verify(OTPChallenge.Purpose.WARRANTY_ACCESS, sale, request.POST.get("code", ""),
                                ratelimit.client_ip(request), session_ref=ref)
        if result.ok:  # code correct -> open the private pages for 30 min
            _grant_access(request, unit_id)
            messages.success(request, "Verified. You can now view your warranty for the next 30 minutes.")
            return redirect("portal:warranty", unit_id=unit_id)
        error = result.error

    challenge = otp.live_challenge(OTPChallenge.Purpose.WARRANTY_ACCESS, sale, session_ref=ref)
    cooldown = 0
    if challenge:
        cooldown = max(0, int(settings.OTP_RESEND_COOLDOWN_SECONDS - (timezone.now() - challenge.created_at).total_seconds()))
    return render(request, "portal/code.html", {"sale": sale, "challenge": challenge, "error": error, "cooldown": cooldown,
                                                "has_email": bool(sale.customer.email)})


# ---------------------------------------------------------------------------
# Private pages (require has_access)
# ---------------------------------------------------------------------------
def _require_access(request, unit_id):
    # returns a redirect if not verified, None if ok (used at the top of private views)
    if not has_access(request, unit_id):
        messages.info(request, "Please verify your identity to continue.")
        return redirect("portal:verify", unit_id=unit_id)
    return None


@never_cache
def warranty(request, unit_id):
    blocked = _require_access(request, unit_id)
    if blocked:
        return blocked
    sale = _sale_or_404(unit_id)
    return render(request, "portal/warranty.html", {"sale": sale, "w": sale.warranty, "delivery": sale.current_delivery,
                                                    "claims": sale.warranty.claims.prefetch_related("events")})


@never_cache
def card(request, unit_id, fmt):
    blocked = _require_access(request, unit_id)
    if blocked:
        return blocked
    sale = _sale_or_404(unit_id)
    if fmt == "pdf":
        data, ctype = documents.warranty_card_pdf(sale), "application/pdf"
    elif fmt == "png":
        data, ctype = documents.warranty_card_png(sale), "image/png"
    else:
        raise Http404
    response = HttpResponse(data, content_type=ctype)
    response["Content-Disposition"] = f'attachment; filename="warranty-{sale.unit_id}.{fmt}"'
    response["Cache-Control"] = "private, no-store"
    return response


@never_cache
def claim_new(request, unit_id):
    blocked = _require_access(request, unit_id)
    if blocked:
        return blocked
    sale = _sale_or_404(unit_id)
    w = sale.warranty
    open_claim = w.claims.filter(status__in=Claim.OPEN_STATUSES).first()  # show it instead of a new form
    form = ClaimForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            # checks: warranty active, no other open claim
            claim = submit_claim(w, form.cleaned_data["issue_description"], form.cleaned_data.get("attachment"))
            messages.success(request, f"Claim {claim.reference} submitted. {sale.product.manufacturer.name} will review it.")
            return redirect("portal:warranty", unit_id=unit_id)
        except ClaimError as exc:
            form.add_error(None, str(exc))
    return render(request, "portal/claim_form.html", {"sale": sale, "w": w, "form": form, "open_claim": open_claim})


def end_session(request, unit_id):
    """Let the customer close their verified access on a shared phone."""
    if request.method == "POST":
        access = request.session.get(SESSION_ACCESS, {})
        access.pop(unit_id, None)  # forget this product's access
        request.session[SESSION_ACCESS] = access
        messages.info(request, "Your private access was closed.")
    return redirect("portal:product", unit_id=unit_id)

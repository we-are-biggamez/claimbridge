"""
Views for accounts: registration, email verification, login/logout, profile and partnerships.

How a Django view works (request -> response):
  1. The URL dispatcher (urls.py) matches the URL and calls the view function.
  2. The view reads request.GET / request.POST, checks permissions, talks to
     the database through models, and
  3. returns an HttpResponse, usually by rendering a template with a context
     dictionary, or a redirect after a successful POST (the "Post/Redirect/Get"
     pattern, so refreshing the page does not resubmit the form).
"""

import logging
import smtplib

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.encoding import force_bytes, force_str
from django.utils.http import url_has_allowed_host_and_scheme, urlsafe_base64_decode, urlsafe_base64_encode
from django.views.decorators.http import require_POST

from catalog.models import ProductModel, RetailStock
from core import ratelimit
from core.access import business_required, manufacturer_required, retailer_required, safe_next
from core.pagination import paginate
from sales.models import Sale

from . import services
from .forms import (AccountForm, LoginForm, OrganizationProfileForm, PartnershipRequestForm, RegistrationForm,
                    ResponseNoteForm)
from .models import Organization, Partnership, User

LOGIN_FAIL_LIMIT = 5          # failed logins allowed ...
LOGIN_FAIL_WINDOW = 15 * 60   # ... per 15 minutes per IP + email


# ---------------------------------------------------------------------------
# Registration and email verification
# ---------------------------------------------------------------------------
def register_choice(request):
    """Step 1: choose to register as a manufacturer or a retailer."""
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    # The role cards are radio buttons in a GET form: "Continue" sends ?role=...
    role = request.GET.get("role")
    if role in Organization.Role.values:
        return redirect("accounts:register", role=role)
    return render(request, "accounts/register_choice.html")

logger = logging.getLogger(__name__)


def register(request, role):
    """Step 2: registration form. Creates the user + organization in one transaction."""
    if role not in Organization.Role.values:
        raise Http404
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    form = RegistrationForm(request.POST or None, request.FILES or None, role=role)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        with transaction.atomic():
            user = User.objects.create_user(email=data["email"], password=data["password1"])  # password gets hashed here
            # Retailers: the store name is shown to customers, the business name is kept as legal_name.
            org = Organization(owner=user, role=role, name=data.get("store_name") or data["business_name"],
                               legal_name=data["business_name"], contact_email=data["email"], phone=data["phone"],
                               city=data.get("city", ""), address=data.get("address", ""),
                               support_email=data.get("support_email", ""), support_phone=data.get("support_phone", ""),
                               is_active=False)   # pending activation by the ClaimBridge platform team
            if data.get("logo"):
                org.logo = data["logo"]
            org.save()
        # If the mail server cannot be reached the account is still saved; the next
        # page then says so and offers "Resend link" instead of an error page.
        request.session["verification_email_failed"] = not send_verification_email(request, user)
        request.session["pending_verification_email"] = user.email
        request.session["pending_business_name"] = org.name
        return redirect("accounts:register_done")
    return render(request, "accounts/register.html", {"form": form, "role": role,
                                                       "role_label": Organization.Role(role).label})


def send_verification_email(request, user):
    """
    Email a one-time verification link. The token is created by Django's
    default_token_generator: it is signed with SECRET_KEY and becomes invalid
    once the user's state changes (e.g. after verification or a password change).
    """
    uid = urlsafe_base64_encode(force_bytes(user.pk))  # user id, URL-safe
    token = default_token_generator.make_token(user)
    link = f"{settings.SITE_URL}{reverse('accounts:verify_email', args=[uid, token])}"
    body = render_to_string("accounts/email/verify_email.txt", {"user": user, "link": link})
    try:
        send_mail("Verify your ClaimBridge account", body, settings.DEFAULT_FROM_EMAIL, [user.email])
    except (OSError, smtplib.SMTPException):
        # OSError covers "getaddrinfo failed" (wrong EMAIL_HOST / no internet) and refused
        # connections. The account is already saved, so we log the problem and let the
        # page offer "Resend link" instead of crashing.
        logger.exception("Verification email to %s could not be sent (check EMAIL_* settings)", user.email)
        return False
    return True


def register_done(request):
    return render(request, "accounts/register_done.html", {"email": request.session.get("pending_verification_email"),
                                                           "business": request.session.get("pending_business_name"),
                                                           "email_failed": request.session.get("verification_email_failed")})


def verify_email(request, uidb64, token):
    try:
        user = User.objects.get(pk=force_str(urlsafe_base64_decode(uidb64)))  # decode id from the link
    except (User.DoesNotExist, ValueError, TypeError, OverflowError):
        user = None
    if user and default_token_generator.check_token(user, token):
        user.email_verified = True  # gate 1 passed (gate 2 = admin activation)
        user.save(update_fields=["email_verified"])
        org = user.organization
        if org is not None and not org.is_active:
            # Email confirmed, but the platform team has not activated the business yet.
            return render(request, "accounts/register_done.html", {"email": user.email, "business": org.name, "verified": True})
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, "Email verified. Welcome to ClaimBridge!")
        return redirect("dashboard:home")
    return render(request, "accounts/verify_failed.html", status=400)


@require_POST
def resend_verification(request):
    """Resend the link. Always shows the same message so emails cannot be enumerated."""
    email = (request.POST.get("email") or "").lower().strip()
    key = f"resend-verify:{ratelimit.client_ip(request)}"
    if not ratelimit.is_limited(key, 5):
        ratelimit.hit(key, 3600)
        user = User.objects.filter(email__iexact=email, email_verified=False).first()
        if user:
            request.session["verification_email_failed"] = not send_verification_email(request, user)
    messages.info(request, "If that account exists and is not verified yet, a new link has been sent.")
    request.session["pending_verification_email"] = email
    return redirect("accounts:register_done")


# ---------------------------------------------------------------------------
# Login / logout
# ---------------------------------------------------------------------------
def login_view(request):
    """
    Sign in with email + password.

    Brute-force protection: after 5 failed attempts for the same IP + email the
    form is locked for 15 minutes (counter kept in the cache, see core/ratelimit.py).
    """
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    form = LoginForm(request.POST or None, request=request)
    locked = False
    unverified_email = None
    if request.method == "POST":
        key = f"login-fail:{ratelimit.client_ip(request)}:{(request.POST.get('email') or '').lower()}"
        if ratelimit.is_limited(key, LOGIN_FAIL_LIMIT):
            locked = True
            form.add_error(None, "Too many failed attempts. Please wait 15 minutes or reset your password.")
        elif form.is_valid():
            user = form.user
            if not user.email_verified and not user.is_staff:
                unverified_email = user.email
                form.add_error(None, "Please verify your email address first. Check your inbox for the link.")
            elif user.organization and not user.organization.is_active:
                form.add_error(None, "This business is not active. New businesses are activated by the ClaimBridge "
                                     "platform team; we email you as soon as yours is active.")
            else:
                ratelimit.reset(key)
                login(request, user)          # creates the session and sets the session cookie
                if not form.cleaned_data.get("remember"):
                    request.session.set_expiry(0)   # session ends when the browser closes
                next_url = request.POST.get("next") or request.GET.get("next")
                if next_url and url_has_allowed_host_and_scheme(next_url, {request.get_host()}, request.is_secure()):
                    return redirect(next_url)
                if user.is_staff and not user.organization:
                    return redirect("admin:index")
                return redirect("dashboard:home")
        else:
            ratelimit.hit(key, LOGIN_FAIL_WINDOW)
    return render(request, "accounts/login.html", {"form": form, "locked": locked, "unverified_email": unverified_email,
                                                   "next": request.GET.get("next", "")})


@require_POST
def logout_view(request):
    logout(request)   # deletes the session on the server
    messages.info(request, "You have been signed out.")
    return redirect("core:landing")


# ---------------------------------------------------------------------------
# Profile and password
# ---------------------------------------------------------------------------
@business_required
def profile(request):
    org = request.org
    # two forms on one page; prefix keeps their field names apart
    form = OrganizationProfileForm(request.POST or None, request.FILES or None, instance=org, prefix="org")
    account_form = AccountForm(request.POST or None, instance=request.user, prefix="acc")
    if request.method == "POST" and form.is_valid() and account_form.is_valid():
        form.save()
        account_form.save()
        messages.success(request, "Profile saved.")
        return redirect("accounts:profile")
    return render(request, "accounts/profile.html", {"form": form, "account_form": account_form})


@business_required
def password_change(request):
    form = PasswordChangeForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)  # keep the user logged in after changing the password
        messages.success(request, "Password changed.")
        return redirect("accounts:profile")
    return render(request, "accounts/password_change.html", {"form": form})


# ---------------------------------------------------------------------------
# Manufacturer: retail partner requests
# ---------------------------------------------------------------------------
@manufacturer_required
def partner_list(request):
    """Tabs: pending requests / approved partners / history (rejected + revoked)."""
    tab = request.GET.get("tab", "pending")  # ?tab=pending|approved|history
    base = Partnership.objects.filter(manufacturer=request.org).select_related("retailer")
    counts = {  # badge numbers on the tabs
        "pending": base.filter(status="pending").count(),
        "approved": base.filter(status="approved").count(),
        "history": base.filter(status__in=["rejected", "revoked"]).count(),
    }
    if tab == "approved":
        qs = base.filter(status="approved")
    elif tab == "history":
        qs = base.filter(status__in=["rejected", "revoked"])
    else:
        tab = "pending"
        qs = base.filter(status="pending")
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(retailer__name__icontains=q) | Q(retailer__city__icontains=q))
    if tab == "approved":
        qs = qs.annotate(stock_units=Count("retailer__stock"))
    qs = qs.order_by("-requested_at")
    return render(request, "accounts/partner_list.html", {"page_obj": paginate(request, qs), "tab": tab, "counts": counts,
                                                         "q": q, "note_form": ResponseNoteForm()})


@business_required
def partner_detail(request, pk):
    """
    One partnership seen from either side. Object-level authorization: the
    partnership must involve the current organization, otherwise 404.
    """
    org = request.org
    # Q(...) | Q(...) = OR: I'm either the manufacturer or the retailer of this partnership
    partnership = get_object_or_404(Partnership.objects.select_related("manufacturer", "retailer"),
                                    Q(manufacturer=org) | Q(retailer=org), pk=pk)
    if org.is_manufacturer:  # stock/sales between these two businesses only
        stock = RetailStock.objects.filter(retailer=partnership.retailer, product__manufacturer=org).select_related("product")
        sales = Sale.objects.filter(retailer=partnership.retailer, product__manufacturer=org).select_related("product", "customer")[:8]
    else:
        stock = RetailStock.objects.filter(retailer=org, product__manufacturer=partnership.manufacturer).select_related("product")
        sales = Sale.objects.filter(retailer=org, product__manufacturer=partnership.manufacturer).select_related("product", "customer")[:8]
    totals = {"allocated": sum(s.allocated for s in stock), "sold": sum(s.sold for s in stock), "available": sum(s.available for s in stock)}
    products = None
    if org.is_retailer and partnership.status == "approved":  # shop can browse the catalog once approved
        products = ProductModel.objects.filter(manufacturer=partnership.manufacturer, is_active=True).select_related("category")
    return render(request, "accounts/partner_detail.html", {"p": partnership, "stock": stock, "sales": sales, "totals": totals,
                                                           "products": products, "note_form": ResponseNoteForm()})


@require_POST
@manufacturer_required
def partner_respond(request, pk):
    partnership = get_object_or_404(Partnership, pk=pk, manufacturer=request.org)
    action = request.POST.get("action")
    note = request.POST.get("note", "").strip()[:500]
    try:
        services.respond(partnership, request.org, approve=(action == "approve"), note=note)  # also emails the retailer
        if action == "approve":
            messages.success(request, f"{partnership.retailer.name} is now an approved partner. You can allocate stock.")
        else:
            messages.info(request, f"Request from {partnership.retailer.name} was rejected.")
    except services.PartnershipError as exc:
        messages.error(request, str(exc))
    return redirect(safe_next(request, "accounts:partner_list"))


@require_POST
@business_required
def partner_revoke(request, pk):
    org = request.org
    partnership = get_object_or_404(Partnership, Q(manufacturer=org) | Q(retailer=org), pk=pk)
    try:
        # either side can end it; old sales/warranties stay valid
        services.revoke(partnership, org, note=request.POST.get("note", "").strip()[:500])
        messages.success(request, "Connection revoked. Existing sales and warranties remain valid.")
    except services.PartnershipError as exc:
        messages.error(request, str(exc))
    return redirect("accounts:partner_detail", pk=pk)


# ---------------------------------------------------------------------------
# Retailer: discover manufacturers and manage connections
# ---------------------------------------------------------------------------
@retailer_required
def discover(request):
    """Search active manufacturers by name or city and see the connection status for each."""
    q = request.GET.get("q", "").strip()
    manufacturers = (Organization.objects.filter(role=Organization.Role.MANUFACTURER, is_active=True)
                     .annotate(product_count=Count("products", filter=Q(products__is_active=True), distinct=True))
                     .order_by("name"))
    if q:
        manufacturers = manufacturers.filter(Q(name__icontains=q) | Q(city__icontains=q) | Q(description__icontains=q))
    # {manufacturer_id: 'pending'|'approved'} so each card shows the right button
    status_by_manufacturer = dict(
        Partnership.objects.filter(retailer=request.org, status__in=["pending", "approved"])
        .values_list("manufacturer_id", "status"))
    page_obj = paginate(request, manufacturers, per_page=12)
    for m in page_obj:
        m.connection_status = status_by_manufacturer.get(m.pk)
    return render(request, "accounts/discover.html", {"page_obj": page_obj, "q": q, "form": PartnershipRequestForm()})


@require_POST
@retailer_required
def partnership_request(request, manufacturer_id):
    manufacturer = get_object_or_404(Organization, pk=manufacturer_id, role=Organization.Role.MANUFACTURER, is_active=True)
    form = PartnershipRequestForm(request.POST)
    message = form.cleaned_data["message"] if form.is_valid() else ""
    try:
        services.request_partnership(request.org, manufacturer, message)  # emails the manufacturer
        messages.success(request, f"Connection request sent to {manufacturer.name}.")
    except services.PartnershipError as exc:
        messages.error(request, str(exc))
    return redirect(safe_next(request, "accounts:discover"))


@retailer_required
def connection_list(request):
    tab = request.GET.get("tab", "approved")
    base = Partnership.objects.filter(retailer=request.org).select_related("manufacturer")
    counts = {"approved": base.filter(status="approved").count(), "pending": base.filter(status="pending").count(),
              "history": base.filter(status__in=["rejected", "revoked"]).count()}
    status_map = {"approved": ["approved"], "pending": ["pending"], "history": ["rejected", "revoked"]}  # tab -> statuses
    if tab not in status_map:
        tab = "approved"
    qs = base.filter(status__in=status_map[tab])
    return render(request, "accounts/connection_list.html", {"page_obj": paginate(request, qs), "tab": tab, "counts": counts})


@require_POST
@retailer_required
def connection_withdraw(request, pk):
    partnership = get_object_or_404(Partnership, pk=pk, retailer=request.org)
    try:
        services.withdraw(partnership, request.org)
        messages.info(request, "Request withdrawn.")
    except services.PartnershipError as exc:
        messages.error(request, str(exc))
    return redirect(reverse("accounts:connection_list") + "?tab=pending")

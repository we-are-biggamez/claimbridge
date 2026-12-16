"""
Delivery views.

Retailer (logged in):    delivery list, delivery detail with dispatch / resend /
                         reassign / cancel, saved delivery contacts.
Manufacturer:            read-only delivery STATUS for its own products
                         (no address or customer contact, PRD FR-05).
Delivery person (public): /d/<token>/ — no login. The random token in the link is
                         the only permission, and it works for ONE delivery only.
"""

from django.contrib import messages
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from core import ratelimit
from core.access import business_required, retailer_required, safe_next
from core.identifiers import mask_phone
from core.pagination import paginate
from sales.models import Sale

from . import otp, services
from .forms import DeliveryContactForm, DispatchForm, OTPForm
from .models import Delivery, DeliveryContact, OTPChallenge


# ---------------------------------------------------------------------------
# Business side
# ---------------------------------------------------------------------------
@business_required
def delivery_list(request):
    org = request.org
    qs = Delivery.objects.select_related("sale__product", "sale__customer", "sale__retailer", "contact")
    qs = qs.filter(sale__retailer=org) if org.is_retailer else qs.filter(sale__product__manufacturer=org)
    counts = {s: qs.filter(status=s).count() for s in Delivery.Status.values}
    status = request.GET.get("status", "")
    if status in Delivery.Status.values:
        qs = qs.filter(status=status)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(sale__unit_id=q.replace(" ", "")) | Q(sale__customer__full_name__icontains=q) | Q(contact__name__icontains=q))
    return render(request, "deliveries/list.html", {"page_obj": paginate(request, qs), "counts": counts, "status": status, "q": q})


@retailer_required
def delivery_detail(request, pk):
    delivery = get_object_or_404(Delivery.objects.select_related("sale__product", "sale__customer", "contact", "sale__warranty"),
                                 pk=pk, sale__retailer=request.org)
    form = DispatchForm(retailer=request.org, initial={"contact": delivery.contact_id})
    otps = delivery.otps.all()[:6]
    return render(request, "deliveries/detail.html", {"delivery": delivery, "form": form, "otps": otps,
                                                      "contact_form": DeliveryContactForm(retailer=request.org)})


@require_POST
@retailer_required
def delivery_dispatch(request, pk):
    """Assign, resend or reassign. Every dispatch creates a NEW link; the old one stops working."""
    delivery = get_object_or_404(Delivery, pk=pk, sale__retailer=request.org)
    form = DispatchForm(request.POST, retailer=request.org)
    if not form.is_valid():
        messages.error(request, "Choose a delivery person.")
        return redirect("deliveries:detail", pk=pk)
    try:
        result = services.dispatch(delivery, form.cleaned_data["contact"])
        if result.ok:
            messages.success(request, f"Private delivery link sent to {form.cleaned_data['contact'].name}. Previous links no longer work.")
        else:
            messages.error(request, f"Could not send the link: {result.error} The delivery stays pending.")
    except services.DeliveryError as exc:
        messages.error(request, str(exc))
    return redirect("deliveries:detail", pk=pk)


@require_POST
@retailer_required
def delivery_cancel(request, pk):
    delivery = get_object_or_404(Delivery, pk=pk, sale__retailer=request.org)
    try:
        services.cancel(delivery, request.POST.get("reason", "").strip() or "Cancelled by retailer")
        messages.info(request, "Delivery cancelled. The sale remains recorded; you can arrange a new delivery.")
    except services.DeliveryError as exc:
        messages.error(request, str(exc))
    return redirect("deliveries:detail", pk=pk)


@require_POST
@retailer_required
def new_for_sale(request, sale_pk):
    sale = get_object_or_404(Sale, pk=sale_pk, retailer=request.org)
    try:
        delivery = services.create_new_delivery(sale)
        messages.success(request, "New delivery created. Assign a delivery person to send the link.")
        return redirect("deliveries:detail", pk=delivery.pk)
    except services.DeliveryError as exc:
        messages.error(request, str(exc))
        return redirect("sales:detail", pk=sale.pk)


@retailer_required
def contact_list(request):
    form = DeliveryContactForm(request.POST or None, retailer=request.org)
    if request.method == "POST" and form.is_valid():
        contact = form.save(commit=False)
        contact.retailer = request.org
        contact.save()
        messages.success(request, f"{contact.name} saved as a delivery contact.")
        return redirect(safe_next(request, "deliveries:contact_list"))
    contacts = DeliveryContact.objects.filter(retailer=request.org).order_by("-is_active", "name")
    from django.db.models import Count
    contacts = contacts.annotate(delivered=Count("deliveries", filter=Q(deliveries__status="delivered")),
                                 open_jobs=Count("deliveries", filter=Q(deliveries__status="assigned")))
    return render(request, "deliveries/contacts.html", {"form": form, "contacts": contacts})


@require_POST
@retailer_required
def contact_edit(request, pk):
    contact = get_object_or_404(DeliveryContact, pk=pk, retailer=request.org)
    form = DeliveryContactForm(request.POST, instance=contact, retailer=request.org)
    if form.is_valid():
        form.save()
        messages.success(request, "Contact updated.")
    else:
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
    return redirect("deliveries:contact_list")


@require_POST
@retailer_required
def contact_toggle(request, pk):
    contact = get_object_or_404(DeliveryContact, pk=pk, retailer=request.org)
    contact.is_active = not contact.is_active
    contact.save(update_fields=["is_active"])
    messages.success(request, f"{contact.name} {'re-activated' if contact.is_active else 'archived'}.")
    return redirect("deliveries:contact_list")


# ---------------------------------------------------------------------------
# Public delivery link (delivery person, no account)
# ---------------------------------------------------------------------------
@never_cache
def agent(request, token):
    """
    The private page the delivery person opens from the SMS.

    Shows only what is needed for the job: item, address, map link and the
    customer's name + phone. Never the CNIC, other sales, or the warranty card.
    The token is a bearer secret, so it is never logged or shown back.
    """
    if ratelimit.is_limited(f"dlink-ip:{ratelimit.client_ip(request)}", 60):
        return render(request, "deliveries/agent_invalid.html", {"reason": "busy"}, status=429)
    delivery = services.find_by_token(token)
    if delivery is None:
        ratelimit.hit(f"dlink-ip:{ratelimit.client_ip(request)}", 600)   # count bad tokens to slow down guessing
        return render(request, "deliveries/agent_invalid.html", {"reason": "invalid"}, status=404)
    if delivery.status == Delivery.Status.DELIVERED:
        return render(request, "deliveries/agent_done.html", {"delivery": delivery})
    if not delivery.link_is_usable:
        return render(request, "deliveries/agent_invalid.html", {"reason": "expired" if delivery.status == "assigned" else "revoked"}, status=410)

    ip = ratelimit.client_ip(request)
    form = OTPForm()
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "send":
            channel = request.POST.get("channel", "sms")
            if channel not in OTPChallenge.Channel.values:
                channel = "sms"
            result = services.send_handover_otp(delivery, channel, ip)
            if result.ok:
                messages.success(request, f"Code sent to the customer ({result.challenge.sent_to}).")
            else:
                messages.error(request, result.error)
            return redirect("delivery_agent", token=token)
        if action == "verify":
            form = OTPForm(request.POST)
            if form.is_valid():
                result = services.confirm_handover(delivery.pk, form.cleaned_data["code"], ip)
                if result.ok:
                    return redirect("delivery_agent", token=token)  # shows the "Delivered" page
                form.add_error("code", result.error)

    challenge = otp.live_challenge(OTPChallenge.Purpose.DELIVERY, delivery)
    cooldown = 0
    if challenge:
        from django.conf import settings
        from django.utils import timezone
        elapsed = (timezone.now() - challenge.created_at).total_seconds()
        cooldown = max(0, int(settings.OTP_RESEND_COOLDOWN_SECONDS - elapsed))
    return render(request, "deliveries/agent.html", {
        "delivery": delivery, "sale": delivery.sale, "challenge": challenge, "form": form, "cooldown": cooldown,
        "customer_phone": delivery.sale.customer.mobile, "has_email": bool(delivery.sale.customer.email),
        "masked_phone": mask_phone(delivery.sale.customer.mobile),
    })

"""Values available in every template (e.g. {{ current_org }})."""

from django.conf import settings
from django.urls import reverse


def _notifications(org):
    """
    Items for the bell menu in the top bar. Each item is a small dict with a
    title, a line of detail, an icon name and the page that handles it.
    Only things that need the owner's attention are listed (max 6).
    """
    from accounts.models import Partnership
    from deliveries.models import Delivery
    from warranties.models import Claim

    items = []
    if org.is_manufacturer:
        for p in Partnership.objects.filter(manufacturer=org, status="pending").select_related("retailer")[:3]:
            items.append({"icon": "inbox", "title": "Connection request",
                          "text": f"{p.retailer.name} wants to sell your products.",
                          "url": reverse("accounts:partner_detail", args=[p.pk])})
        claims = (Claim.objects.filter(warranty__sale__product__manufacturer=org, status__in=Claim.OPEN_STATUSES)
                  .select_related("warranty__sale__product")[:3])
        for c in claims:
            items.append({"icon": "wrench", "title": f"Warranty claim {c.reference}",
                          "text": f"{c.warranty.sale.product.name} · {c.get_status_display()}",
                          "url": reverse("warranties:claim_detail", args=[c.pk])})
    else:
        deliveries = (Delivery.objects.filter(sale__retailer=org, status__in=Delivery.OPEN_STATUSES)
                      .select_related("sale__product")[:3])
        for d in deliveries:
            items.append({"icon": "truck", "title": f"Delivery {d.get_status_display().lower()}",
                          "text": f"{d.sale.product.name} · {d.sale.unit_id}",
                          "url": reverse("deliveries:detail", args=[d.pk])})
        claims = (Claim.objects.filter(warranty__sale__retailer=org, status__in=Claim.OPEN_STATUSES)
                  .select_related("warranty__sale__product")[:3])
        for c in claims:
            items.append({"icon": "wrench", "title": f"Warranty claim {c.reference}",
                          "text": f"{c.warranty.sale.product.name} · {c.get_status_display()}",
                          "url": reverse("warranties:claim_detail", args=[c.pk])})
    return items


def claimbridge(request):
    """
    Adds the logged-in user's organization and a few settings to every template,
    so the sidebar and header can show the right business name and menu.
    """
    org = None
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        org = user.organization
    nav_counts = {}
    notifications = []
    if org is not None:
        # Small counts in the sidebar (pending requests, open claims, pending deliveries).
        from accounts.models import Partnership
        from deliveries.models import Delivery
        from warranties.models import Claim
        if org.is_manufacturer:
            nav_counts["pending_requests"] = Partnership.objects.filter(manufacturer=org, status="pending").count()
            nav_counts["open_claims"] = Claim.objects.filter(
                warranty__sale__product__manufacturer=org, status__in=Claim.OPEN_STATUSES).count()
        else:
            nav_counts["pending_deliveries"] = Delivery.objects.filter(
                sale__retailer=org, status__in=Delivery.OPEN_STATUSES).count()
            nav_counts["open_claims"] = Claim.objects.filter(
                warranty__sale__retailer=org, status__in=Claim.OPEN_STATUSES).count()
        notifications = _notifications(org)
    return {
        "current_org": org,
        "nav_counts": nav_counts,
        "notifications": notifications,
        "is_manufacturer": bool(org and org.is_manufacturer),
        "is_retailer": bool(org and org.is_retailer),
        "messaging_simulated": settings.MESSAGING_MODE != "live",
        "debug": settings.DEBUG,
    }

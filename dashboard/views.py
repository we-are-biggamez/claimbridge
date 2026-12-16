"""Overview dashboards (one per role) and the manufacturer reports page."""

from django.shortcuts import render

from core.access import business_required, manufacturer_required

from . import services


@business_required
def home(request):
    """Send each role to its own overview. The same URL works for both."""
    org = request.org
    if org.is_manufacturer:
        return render(request, "dashboard/manufacturer.html", services.manufacturer_overview(org))
    return render(request, "dashboard/retailer.html", services.retailer_overview(org))


@manufacturer_required
def reports(request):
    try:
        days = int(request.GET.get("days", 90))
    except ValueError:
        days = 90
    days = days if days in (30, 90, 365) else 90
    context = services.manufacturer_report(request.org, days)
    context["days"] = days
    return render(request, "dashboard/reports.html", context)

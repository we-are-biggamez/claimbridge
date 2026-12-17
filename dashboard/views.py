"""Overview dashboards (one per role) and the manufacturer reports page."""

from django.shortcuts import render

from core.access import business_required

from . import services


@business_required
def home(request):
    """Send each role to its own overview. The same URL works for both."""
    org = request.org  # set by the decorator
    if org.is_manufacturer:
        return render(request, "dashboard/manufacturer.html", services.manufacturer_overview(org))
    return render(request, "dashboard/retailer.html", services.retailer_overview(org))


@business_required
def reports(request):
    # one URL, two reports: manufacturers see sales of their products, shops see their profit
    # ?days=30|90|365, anything else falls back to 90
    try:
        days = int(request.GET.get("days", 90))
    except ValueError:
        days = 90
    days = days if days in (30, 90, 365) else 90
    if request.org.is_retailer:
        context = services.retailer_report(request.org, days)
        template = "dashboard/retailer_reports.html"
    else:
        context = services.manufacturer_report(request.org, days)
        template = "dashboard/reports.html"
    context["days"] = days  # so the template can highlight the active filter
    return render(request, template, context)

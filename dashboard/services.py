"""
Statistics for the dashboards and reports.

All numbers are computed from the real PostgreSQL data with the Django ORM
(COUNT/SUM queries); nothing is hard-coded. Each function receives the
organization so a business only ever sees its own numbers.
"""

from datetime import date, timedelta

from django.db.models import Count, Sum
from django.db.models.functions import TruncMonth
from django.urls import reverse
from django.utils import timezone

from accounts.models import Partnership
from catalog.models import ProductModel, RetailStock, StockMovement
from deliveries.models import Delivery
from sales.models import Customer, Sale
from warranties.models import Claim, Warranty


def month_starts(n=6):
    """First day of each of the last n months, oldest first."""
    today = timezone.localdate().replace(day=1)
    months = []
    for i in range(n - 1, -1, -1):
        y, m = today.year, today.month - i
        while m <= 0:
            m += 12
            y -= 1
        months.append(date(y, m, 1))
    return months


def monthly_sales(sales_qs, n=6):
    """[{label: 'Dec', value: 12, height: 80}, ...] for a CSS bar chart."""
    counts = {row["month"].date() if hasattr(row["month"], "date") else row["month"]: row["n"]
              for row in sales_qs.annotate(month=TruncMonth("created_at")).values("month").annotate(n=Count("id"))}
    months = month_starts(n)
    values = [counts.get(m, 0) for m in months]
    peak = max(values) or 1
    return [{"label": m.strftime("%b"), "value": v, "height": max(3, round(v * 100 / peak))} for m, v in zip(months, values)]


def recent_activity(org, limit=5):
    """
    The "Recent activity" timeline on the manufacturer overview: the newest
    claims, verified deliveries, sales and stock allocations, merged and sorted
    by time. Each item has a dot colour that matches the Figma timeline item.
    """
    events = []
    for c in (Claim.objects.filter(warranty__sale__product__manufacturer=org)
              .select_related("warranty__sale")[:limit]):
        events.append({"at": c.created_at, "dot": "blue", "title": "Warranty claim submitted",
                       "who": "Customer", "url": reverse("warranties:claim_detail", args=[c.pk])})
    for d in (Delivery.objects.filter(sale__product__manufacturer=org, status="delivered")
              .select_related("sale__retailer").order_by("-delivered_at")[:limit]):
        events.append({"at": d.delivered_at, "dot": "teal", "title": "Delivery verified by customer OTP",
                       "who": d.sale.retailer.name, "url": reverse("sales:detail", args=[d.sale_id])})
    for sale in Sale.objects.filter(product__manufacturer=org).select_related("retailer")[:limit]:
        events.append({"at": sale.created_at, "dot": "teal", "title": f"Sale recorded · {sale.grouped_unit_id}",
                       "who": sale.retailer.name, "url": reverse("sales:detail", args=[sale.pk])})
    for m in (StockMovement.objects.filter(stock__product__manufacturer=org, kind="allocation")
              .select_related("stock__product", "actor")[:limit]):
        events.append({"at": m.created_at, "dot": "teal", "title": f"{m.quantity} × {m.stock.product.sku} allocated",
                       "who": m.actor.full_name if m.actor else "ClaimBridge", "url": reverse("catalog:movements")})
    events = [e for e in events if e["at"]]
    events.sort(key=lambda e: e["at"], reverse=True)
    return events[:limit]


def manufacturer_overview(org):
    today = timezone.localdate()
    sales = Sale.objects.filter(product__manufacturer=org)
    warranties = Warranty.objects.filter(sale__product__manufacturer=org)
    stock = RetailStock.objects.filter(product__manufacturer=org)
    stock_totals = stock.aggregate(allocated=Sum("allocated"), sold=Sum("sold"), available=Sum("available"))
    return {
        "stats": {
            "retailers": Partnership.objects.filter(manufacturer=org, status="approved").count(),
            "pending_requests": Partnership.objects.filter(manufacturer=org, status="pending").count(),
            "products": ProductModel.objects.filter(manufacturer=org, is_active=True).count(),
            "available": stock_totals["available"] or 0,
            "allocated": stock_totals["allocated"] or 0,
            "sales_total": sales.count(),
            "sales_month": sales.filter(created_at__date__gte=today.replace(day=1)).count(),
            "pending_deliveries": Delivery.objects.filter(sale__product__manufacturer=org, status__in=Delivery.OPEN_STATUSES).count(),
            "active_warranties": warranties.active().count(),
            "open_claims": Claim.objects.filter(warranty__sale__product__manufacturer=org, status__in=Claim.OPEN_STATUSES).count(),
            "in_review": Claim.objects.filter(warranty__sale__product__manufacturer=org, status="in_review").count(),
            "sold": stock_totals["sold"] or 0,
        },
        "chart": monthly_sales(sales),
        "activity": recent_activity(org),
        "now": timezone.localtime(),
        "stock_rows": stock.select_related("retailer", "product").order_by("retailer__name", "product__sku")[:8],
        "recent_sales": sales.select_related("product", "retailer", "customer", "warranty").prefetch_related("deliveries")[:6],
        "pending_requests": Partnership.objects.filter(manufacturer=org, status="pending").select_related("retailer")[:4],
        "open_claims": Claim.objects.filter(warranty__sale__product__manufacturer=org, status__in=Claim.OPEN_STATUSES)
                                    .select_related("warranty__sale__retailer")[:5],
    }


def retailer_overview(org):
    today = timezone.localdate()
    sales = Sale.objects.filter(retailer=org)
    stock = RetailStock.objects.filter(retailer=org)
    return {
        "stats": {
            "available": stock.aggregate(n=Sum("available"))["n"] or 0,
            "sku_count": stock.filter(available__gt=0).count(),
            "sales_total": sales.count(),
            "sales_month": sales.filter(created_at__date__gte=today.replace(day=1)).count(),
            "revenue_month": sales.filter(created_at__date__gte=today.replace(day=1)).aggregate(n=Sum("selling_price"))["n"] or 0,
            "pending_deliveries": Delivery.objects.filter(sale__retailer=org, status__in=Delivery.OPEN_STATUSES).count(),
            "active_warranties": Warranty.objects.filter(sale__retailer=org).active().count(),
            "customers": Customer.objects.filter(retailer=org).count(),
            "manufacturers": Partnership.objects.filter(retailer=org, status="approved").count(),
            "open_claims": Claim.objects.filter(warranty__sale__retailer=org, status__in=Claim.OPEN_STATUSES).count(),
        },
        "chart": monthly_sales(sales),
        "now": timezone.localtime(),
        "low_stock": stock.select_related("product__manufacturer").filter(available__lte=3).order_by("available")[:5],
        "recent_sales": sales.select_related("product", "customer", "warranty")[:6],
        "deliveries": Delivery.objects.filter(sale__retailer=org, status__in=Delivery.OPEN_STATUSES)
                                      .select_related("sale__product", "sale__customer", "contact")[:5],
    }


def manufacturer_report(org, days):
    since = timezone.now() - timedelta(days=days)
    sales = Sale.objects.filter(product__manufacturer=org, created_at__gte=since)
    total = sales.count()
    by_retailer = list(sales.values("retailer__name").annotate(n=Count("id")).order_by("-n")[:8])
    by_product = list(sales.values("product__name", "product__sku").annotate(n=Count("id")).order_by("-n")[:8])
    for rows in (by_retailer, by_product):
        peak = max([r["n"] for r in rows] or [1])
        for r in rows:
            r["pct"] = round(r["n"] * 100 / peak)
    claims = Claim.objects.filter(warranty__sale__product__manufacturer=org, created_at__gte=since)
    claim_counts = {s.value: claims.filter(status=s).count() for s in Claim.Status}
    warranties = Warranty.objects.filter(sale__product__manufacturer=org)
    deliveries = Delivery.objects.filter(sale__product__manufacturer=org, created_at__gte=since)
    delivered = deliveries.filter(status="delivered").count()
    return {
        "total_sales": total,
        "pickup": sales.filter(fulfilment="pickup").count(),
        "delivery": sales.filter(fulfilment="delivery").count(),
        "chart": monthly_sales(Sale.objects.filter(product__manufacturer=org), n=12 if days > 180 else 6),
        "by_retailer": by_retailer, "by_product": by_product,
        "claims": claim_counts, "claims_total": claims.count(),
        "claim_rate": round(claims.count() * 100 / total, 1) if total else 0,
        "warranty": {"active": warranties.active().count(), "pending": warranties.pending().count(), "expired": warranties.expired().count()},
        "deliveries_total": deliveries.count(), "delivered": delivered,
        "delivery_rate": round(delivered * 100 / deliveries.count()) if deliveries.count() else 0,
    }

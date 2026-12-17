"""
Statistics for the dashboards and reports.

All numbers are computed from the real PostgreSQL data with the Django ORM
(COUNT/SUM queries); nothing is hard-coded. Each function receives the
organization so a business only ever sees its own numbers.
"""

from datetime import date, timedelta

from django.db.models import Count, DecimalField, ExpressionWrapper, F, Sum
from django.db.models.functions import TruncMonth
from django.urls import reverse
from django.utils import timezone

from accounts.models import Partnership
from catalog.models import ProductModel, RetailStock, StockMovement
from deliveries.models import Delivery
from sales.models import Customer, Order, Sale
from warranties.models import Claim, Warranty


def money(qs, field):
    """SUM of a money column, 0 instead of None when there are no rows."""
    return qs.aggregate(n=Sum(field))["n"] or 0


def supplied_value(movements):
    """Value of stock allocated to retailers = SUM(quantity x price to retailer at that time)."""
    value = ExpressionWrapper(F("quantity") * F("unit_price"), output_field=DecimalField(max_digits=16, decimal_places=2))
    return movements.filter(kind="allocation", unit_price__isnull=False).aggregate(n=Sum(value))["n"] or 0


def month_starts(n=6):
    """First day of each of the last n months, oldest first."""
    today = timezone.localdate().replace(day=1)
    months = []
    for i in range(n - 1, -1, -1):  # i = months ago, oldest first
        y, m = today.year, today.month - i
        while m <= 0:  # wrap into the previous year
            m += 12
            y -= 1
        months.append(date(y, m, 1))
    return months


def monthly_sales(sales_qs, n=6):
    """[{label: 'Dec', value: 12, height: 80}, ...] for a CSS bar chart."""
    # GROUP BY month -> {date(2026,12,1): 12, ...}
    counts = {row["month"].date() if hasattr(row["month"], "date") else row["month"]: row["n"]
              for row in sales_qs.annotate(month=TruncMonth("created_at")).values("month").annotate(n=Count("id"))}
    months = month_starts(n)
    values = [counts.get(m, 0) for m in months]  # 0 for months with no sales
    peak = max(values) or 1  # tallest bar = 100% height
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
    for d in (Delivery.objects.filter(order__sales__product__manufacturer=org, status="delivered").distinct()
              .select_related("order__retailer").order_by("-delivered_at")[:limit]):
        events.append({"at": d.delivered_at, "dot": "teal", "title": "Delivery verified by customer OTP",
                       "who": d.order.retailer.name, "url": reverse("sales:order", args=[d.order_id])})
    for sale in Sale.objects.filter(product__manufacturer=org).select_related("retailer")[:limit]:
        events.append({"at": sale.created_at, "dot": "teal", "title": f"Sale recorded · {sale.grouped_unit_id}",
                       "who": sale.retailer.name, "url": reverse("sales:detail", args=[sale.pk])})
    for m in (StockMovement.objects.filter(stock__product__manufacturer=org, kind="allocation")
              .select_related("stock__product", "actor")[:limit]):
        events.append({"at": m.created_at, "dot": "teal", "title": f"{m.quantity} × {m.stock.product.sku} allocated",
                       "who": m.actor.full_name if m.actor else "ClaimBridge", "url": reverse("catalog:movements")})
    # merge the 4 lists, newest first
    events = [e for e in events if e["at"]]
    events.sort(key=lambda e: e["at"], reverse=True)
    return events[:limit]


def manufacturer_overview(org):
    today = timezone.localdate()
    sales = Sale.objects.filter(product__manufacturer=org)
    warranties = Warranty.objects.filter(sale__product__manufacturer=org)
    stock = RetailStock.objects.filter(product__manufacturer=org)
    stock_totals = stock.aggregate(allocated=Sum("allocated"), sold=Sum("sold"), available=Sum("available"))
    month_start = today.replace(day=1)
    # everything below becomes the template context for dashboard/manufacturer.html
    return {
        "stats": {  # the stat cards
            "retailers": Partnership.objects.filter(manufacturer=org, status="approved").count(),
            "pending_requests": Partnership.objects.filter(manufacturer=org, status="pending").count(),
            "products": ProductModel.objects.filter(manufacturer=org, is_active=True).count(),
            "available": stock_totals["available"] or 0,
            "allocated": stock_totals["allocated"] or 0,
            "sales_total": sales.count(),
            "sales_month": sales.filter(created_at__date__gte=today.replace(day=1)).count(),  # since the 1st of this month
            "pending_deliveries": Delivery.objects.filter(order__sales__product__manufacturer=org, status__in=Delivery.OPEN_STATUSES).distinct().count(),
            "active_warranties": warranties.active().count(),
            "open_claims": Claim.objects.filter(warranty__sale__product__manufacturer=org, status__in=Claim.OPEN_STATUSES).count(),
            "in_review": Claim.objects.filter(warranty__sale__product__manufacturer=org, status="in_review").count(),
            "sold": stock_totals["sold"] or 0,
            # money: what retailers owe you for units they sold / stock you supplied this month
            "sold_value_month": money(sales.filter(created_at__date__gte=month_start), "unit_cost"),
            "supplied_value_month": supplied_value(StockMovement.objects.filter(
                stock__product__manufacturer=org, created_at__date__gte=month_start)),
        },
        "chart": monthly_sales(sales),
        "activity": recent_activity(org),
        "now": timezone.localtime(),
        "stock_rows": stock.select_related("retailer", "product").order_by("retailer__name", "product__sku")[:8],
        "recent_sales": sales.select_related("product", "retailer", "customer", "warranty").prefetch_related("order__deliveries")[:6],
        "pending_requests": Partnership.objects.filter(manufacturer=org, status="pending").select_related("retailer")[:4],
        "open_claims": Claim.objects.filter(warranty__sale__product__manufacturer=org, status__in=Claim.OPEN_STATUSES)
                                    .select_related("warranty__sale__retailer")[:5],
    }


def retailer_overview(org):
    today = timezone.localdate()
    sales = Sale.objects.filter(retailer=org)
    stock = RetailStock.objects.filter(retailer=org)
    month_orders = Order.objects.filter(retailer=org, created_at__date__gte=today.replace(day=1))
    revenue_month, cost_month = money(month_orders, "total_amount"), money(month_orders, "total_cost")
    # context for dashboard/retailer.html
    return {
        "stats": {
            "available": stock.aggregate(n=Sum("available"))["n"] or 0,
            "sku_count": stock.filter(available__gt=0).count(),
            "sales_total": sales.count(),
            "sales_month": sales.filter(created_at__date__gte=today.replace(day=1)).count(),
            "revenue_month": revenue_month,
            "cost_month": cost_month,
            "profit_month": revenue_month - cost_month,
            "bills_month": month_orders.count(),
            "pending_deliveries": Delivery.objects.filter(order__retailer=org, status__in=Delivery.OPEN_STATUSES).count(),
            "active_warranties": Warranty.objects.filter(sale__retailer=org).active().count(),
            "customers": Customer.objects.filter(retailer=org).count(),
            "manufacturers": Partnership.objects.filter(retailer=org, status="approved").count(),
            "open_claims": Claim.objects.filter(warranty__sale__retailer=org, status__in=Claim.OPEN_STATUSES).count(),
        },
        "chart": monthly_sales(sales),
        "now": timezone.localtime(),
        # 3 or fewer left = low stock warning
        "low_stock": stock.select_related("product__manufacturer").filter(available__lte=3).order_by("available")[:5],
        "recent_sales": sales.select_related("product", "customer", "warranty")[:6],
        "deliveries": Delivery.objects.filter(order__retailer=org, status__in=Delivery.OPEN_STATUSES)
                                      .select_related("order__customer", "contact")[:5],
    }


def manufacturer_report(org, days):
    since = timezone.now() - timedelta(days=days)  # start of the report window
    sales = Sale.objects.filter(product__manufacturer=org, created_at__gte=since)
    total = sales.count()
    # top 8 retailers / products by number of sales (GROUP BY + COUNT)
    by_retailer = list(sales.values("retailer__name").annotate(n=Count("id")).order_by("-n")[:8])
    by_product = list(sales.values("product__name", "product__sku").annotate(n=Count("id")).order_by("-n")[:8])
    for rows in (by_retailer, by_product):
        peak = max([r["n"] for r in rows] or [1])
        for r in rows:  # bar width relative to the top row
            r["pct"] = round(r["n"] * 100 / peak)
    for r in by_retailer:  # money per retailer: what they owe you for the units they sold
        r["value"] = money(sales.filter(retailer__name=r["retailer__name"]), "unit_cost")
    claims = Claim.objects.filter(warranty__sale__product__manufacturer=org, created_at__gte=since)
    claim_counts = {s.value: claims.filter(status=s).count() for s in Claim.Status}
    warranties = Warranty.objects.filter(sale__product__manufacturer=org)
    deliveries = Delivery.objects.filter(order__sales__product__manufacturer=org, created_at__gte=since).distinct()
    delivered = deliveries.filter(status="delivered").count()
    return {
        "total_sales": total,
        "sold_value": money(sales, "unit_cost"),
        "supplied_value": supplied_value(StockMovement.objects.filter(stock__product__manufacturer=org, created_at__gte=since)),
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


def retailer_report(org, days):
    """Shop's sales, cost and profit for the last `days` days (Reports page for retailers)."""
    since = timezone.now() - timedelta(days=days)
    sales = Sale.objects.filter(retailer=org, created_at__gte=since)
    revenue, cost = money(sales, "selling_price"), money(sales, "unit_cost")

    def grouped(*fields):
        # GROUP BY fields -> units, revenue, cost, profit; biggest profit first
        rows = list(sales.values(*fields).annotate(n=Count("id"), revenue=Sum("selling_price"), cost=Sum("unit_cost")))
        for r in rows:
            r["profit"] = r["revenue"] - r["cost"]
        rows.sort(key=lambda r: r["profit"], reverse=True)
        peak = max([r["profit"] for r in rows if r["profit"] > 0] or [1])
        for r in rows:
            r["pct"] = max(0, round(r["profit"] * 100 / peak))
        return rows[:8]

    return {
        "total_sales": sales.count(),
        "bills": Order.objects.filter(retailer=org, created_at__gte=since).count(),
        # units sold before prices existed have no recorded cost, so their profit looks too high
        "no_cost": sales.filter(unit_cost=0).count(),
        "revenue": revenue, "cost": cost, "profit": revenue - cost,
        "margin": round((revenue - cost) * 100 / revenue, 1) if revenue else 0,
        "chart": monthly_sales(Sale.objects.filter(retailer=org), n=12 if days > 180 else 6),
        "by_product": grouped("product__name", "product__sku"),
        "by_manufacturer": grouped("product__manufacturer__name"),
    }

"""
Sales views: the POS, sale history, sale details, receipts and document downloads.

Who can see a sale?
  * the RETAILER that made it (full details, including customer contact data)
  * the MANUFACTURER of the product (customer name only: no CNIC, phone, email
    or address, as required by PRD FR-06)
Anyone else gets "404 Not Found" (see get_sale_for_request()).
"""

from django.contrib import messages
from django.db.models import Case, Count, IntegerField, Q, Sum, Value, When
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET

from accounts.services import approved_manufacturers
from catalog.models import RetailStock
from core.access import business_required, retailer_required
from core.pagination import paginate
from deliveries.models import Delivery, DeliveryContact
from deliveries.services import dispatch
from integrations.services import get_settings, send_email
from warranties import documents

from . import services
from .forms import POSForm
from .models import Order, Sale


def get_sale_for_request(request, pk):
    """Return the sale if the current business may see it, otherwise raise 404."""
    org = request.org
    # select_related = JOIN in one query (like mongoose populate)
    qs = Sale.objects.select_related("product__manufacturer", "product__category", "retailer", "customer", "warranty", "sold_by")
    if org.is_retailer:
        return get_object_or_404(qs, pk=pk, retailer=org)  # other shop's sale -> 404
    return get_object_or_404(qs, pk=pk, product__manufacturer=org)


# ---------------------------------------------------------------------------
# Point of sale
# ---------------------------------------------------------------------------
@retailer_required
def pos(request):
    """
    The POS screen (PRD FR-03): pick products into a cart, enter the customer once,
    save. Every unit in the cart gets its own unit ID, QR sticker and warranty card.
    """
    org = request.org
    form = POSForm(request.POST or None, retailer=org)  # empty on GET, bound on POST

    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data  # validated values (d["items"] = checked cart lines)
        try:
            # all DB work (stock, customer, bill, units, warranties, delivery) happens in one transaction
            order, created = services.register_order(
                retailer=org, user=request.user, items=d["items"],
                customer_data={"full_name": d["full_name"], "mobile": d["mobile"], "email": d.get("email", ""), "cnic": d["cnic"]},
                order_data=d, idempotency_key=d["idempotency_key"],
            )
        except services.SaleError as exc:
            form.add_error(None, str(exc))  # e.g. not enough stock -> shown on top of the form
        else:
            if not created:  # same form submitted twice -> show the first bill
                messages.info(request, "This sale was already registered; showing the existing bill.")
                return redirect("sales:order", pk=order.pk)
            _after_sale(request, order, d)  # SMS + email, after the commit
            return redirect("sales:order", pk=order.pk)  # Post/Redirect/Get: refresh won't resubmit

    # GET or invalid form: (re)render the POS page
    manufacturers = approved_manufacturers(org).order_by("name")
    return render(request, "sales/pos.html", {
        "form": form, "has_partners": manufacturers.exists(), "manufacturers": manufacturers,
        # on a form error, give the cart back to pos.js so the shop doesn't lose it
        "cart_json": request.POST.get("items", "[]") if request.method == "POST" else "[]",
        "prefill_q": request.GET.get("sku", ""),
    })


def _after_sale(request, order, data):
    """
    Work done AFTER the transaction committed: dispatching the delivery SMS and
    emailing the warranty cards. Failures here never undo the sale; they are shown
    as warnings and the delivery stays Pending for a retry.
    """
    n = order.unit_count
    messages.success(request, f"Sale {order.reference} registered: {n} unit{'s' if n != 1 else ''}, "
                              f"each with its own product ID and warranty card.")
    if order.is_delivery:
        contact = data.get("delivery_contact")
        if not contact and data.get("new_contact_name"):  # rider typed in on the POS -> save as contact
            contact, _ = DeliveryContact.objects.get_or_create(
                retailer=order.retailer, mobile=data["new_contact_mobile"], defaults={"name": data["new_contact_name"]})
        if contact:
            delivery = order.deliveries.get(status__in=Delivery.OPEN_STATUSES)
            result = dispatch(delivery, contact)  # SMS the private link to the rider
            if result.ok:
                messages.success(request, f"Delivery link sent to {contact.name}.")
            else:
                messages.warning(request, f"Delivery is pending: {result.error}")
    cfg = get_settings(order.retailer)  # shop's messaging settings
    if order.customer.email and cfg.send_warranty_email and cfg.email_configured:
        send_warranty_email(order)


def send_warranty_email(order):
    """One plain-text email per bill, with a warranty card PDF for every unit attached."""
    sales = list(order.sales.select_related("product", "warranty").order_by("id"))
    lines = []
    for sale in sales:
        w = sale.warranty
        status = ("active until " + w.end_date.strftime("%d %b %Y")) if w.start_date else "starts when delivery is verified"
        lines.append(f"- {sale.product.name}: product ID {sale.grouped_unit_id}, {w.duration_months}-month warranty, "
                     f"{status}\n  {sale.public_url}")
    body = (f"Dear {order.customer.full_name},\n\nThank you for shopping at {order.retailer.name} (bill {order.reference}).\n\n"
            + "\n".join(lines) +
            f"\n\nOpen a link above (or scan the QR sticker on the product) to view the warranty or submit a claim.\n\n"
            f"{order.retailer.name}")
    attachments = [(f"warranty-{s.unit_id}.pdf", documents.warranty_card_pdf(s), "application/pdf") for s in sales]
    subject = f"Your warrant{'ies' if len(sales) > 1 else 'y'} from {order.retailer.name}"
    return send_email(order.retailer, order.customer.email, subject, body, purpose="warranty_email", attachments=attachments)


def _product_json(stock):
    """One product row for the POS browser (pos.js)."""
    p = stock.product
    return {
        "id": p.pk, "name": p.name, "model_name": p.model_name, "sku": p.sku, "barcode": p.barcode,
        "manufacturer": p.manufacturer.name, "manufacturer_id": p.manufacturer_id,
        "category": p.category.name if p.category else "", "image": p.image.url if p.image else "",
        "warranty_months": p.warranty_months, "available": stock.available,
        "retail_price": str(p.retail_price),  # the shop's cost is not sent: this screen faces the customer
    }


@require_GET
@retailer_required
def product_lookup(request):
    """
    JSON endpoint used by static/js/pos.js to list and search sellable products.

    GET /sales/api/lookup/?q=<name, model, SKU or barcode>&manufacturer=<id, optional>
    Returns the shop's stock from APPROVED manufacturers (in-stock first), with the
    manufacturer's prices. `exact` is the id of a product whose SKU/barcode equals q
    (so a barcode scanner can add it to the cart straight away).
    """
    org = request.org
    q = request.GET.get("q", "").strip()
    stock_qs = (RetailStock.objects
                .filter(retailer=org, product__is_active=True, product__manufacturer__in=approved_manufacturers(org))
                .select_related("product__manufacturer", "product__category"))
    manufacturer = request.GET.get("manufacturer", "")
    if manufacturer.isdigit():
        stock_qs = stock_qs.filter(product__manufacturer_id=int(manufacturer))
    exact = None
    if q:
        # Q() lets us OR conditions: name OR model OR SKU OR barcode contains q
        stock_qs = stock_qs.filter(Q(product__name__icontains=q) | Q(product__model_name__icontains=q)
                                   | Q(product__sku__icontains=q) | Q(product__barcode=q))
        hit = stock_qs.filter(Q(product__sku=q.upper()) | Q(product__barcode=q)).first()
        exact = hit.product_id if hit else None
    # in-stock products first, then by name; 60 is plenty for one screen
    stock_qs = stock_qs.annotate(has_stock=Case(When(available__gt=0, then=Value(1)), default=Value(0),
                                                output_field=IntegerField())).order_by("-has_stock", "product__name")[:60]
    return JsonResponse({"results": [_product_json(s) for s in stock_qs], "exact": exact})


@retailer_required
def success(request, pk):
    """Old 'sale registered' address: the page is now per bill."""
    sale = get_object_or_404(Sale, pk=pk, retailer=request.org)
    return redirect("sales:order", pk=sale.order_id) if sale.order_id else redirect("sales:detail", pk=pk)


# ---------------------------------------------------------------------------
# Bills (orders)
# ---------------------------------------------------------------------------
def _order_for_retailer(request, pk):
    # a bill can hold several manufacturers' products and the shop's cost prices,
    # so only the shop that made it may open it
    return get_object_or_404(Order.objects.select_related("customer", "retailer", "sold_by"), pk=pk, retailer=request.org)


@retailer_required
def order_list(request):
    """All bills of the shop with totals and profit."""
    qs = Order.objects.filter(retailer=request.org).select_related("customer").annotate(units=Count("sales"))
    q = request.GET.get("q", "").strip()
    if q:
        cond = Q(customer__full_name__icontains=q) | Q(sales__unit_id=q.replace(" ", ""))
        if q.upper().startswith("INV-") and q[4:].isdigit():
            cond |= Q(pk=int(q[4:]))
        qs = qs.filter(cond).distinct()
    totals = qs.aggregate(amount=Sum("total_amount"), cost=Sum("total_cost"))
    totals["profit"] = (totals["amount"] or 0) - (totals["cost"] or 0)
    return render(request, "sales/order_list.html", {"page_obj": paginate(request, qs), "q": q, "totals": totals})


@retailer_required
def order_detail(request, pk):
    """The page after checkout: every unit with its ID, sticker and card, plus the bill and profit."""
    order = _order_for_retailer(request, pk)
    return render(request, "sales/order.html", {"order": order, "lines": order.lines(),
                                                "sales": order.sales.select_related("product", "warranty").order_by("id"),
                                                "delivery": order.current_delivery})


@retailer_required
def order_bill(request, pk):
    """Printable bill for the customer (no cost or profit on it)."""
    order = _order_for_retailer(request, pk)
    return render(request, "sales/bill.html", {"order": order, "lines": order.lines()})


@retailer_required
def order_document(request, pk, kind):
    """All warranty cards (cards.pdf) or all QR stickers (stickers.pdf) of a bill in one PDF."""
    order = _order_for_retailer(request, pk)
    sales = list(order.sales.select_related("product__manufacturer", "customer", "warranty", "retailer").order_by("id"))
    if kind == "cards":
        data = documents.warranty_cards_pdf(sales, title=f"Warranty cards {order.reference}")
    elif kind == "stickers":
        data = documents.stickers_pdf(sales, title=f"QR stickers {order.reference}")
    else:
        raise Http404
    response = HttpResponse(data, content_type="application/pdf")
    disposition = "inline" if request.GET.get("inline") else "attachment"
    response["Content-Disposition"] = f'{disposition}; filename="claimbridge-{kind}-{order.reference}.pdf"'
    response["Cache-Control"] = "private, no-store"  # don't cache customer documents
    return response


# ---------------------------------------------------------------------------
# History and details
# ---------------------------------------------------------------------------
@business_required
def sale_list(request):
    org = request.org
    qs = Sale.objects.select_related("product__manufacturer", "retailer", "customer", "warranty", "order")
    # retailer: own sales, manufacturer: sales of its products
    qs = qs.filter(retailer=org) if org.is_retailer else qs.filter(product__manufacturer=org)

    # filters from the query string (?q=&fulfilment=&warranty=&partner=)
    q = request.GET.get("q", "").strip()
    fulfilment = request.GET.get("fulfilment", "")
    warranty = request.GET.get("warranty", "")
    partner = request.GET.get("partner", "")
    if q:
        digits = q.replace(" ", "")
        cond = Q(unit_id=digits) | Q(product__sku__icontains=q) | Q(product__name__icontains=q) | Q(customer__full_name__icontains=q)
        cond |= Q(retailer__name__icontains=q) if org.is_manufacturer else Q(product__manufacturer__name__icontains=q)
        if digits.upper().startswith("SAL-") and digits[4:].isdigit():
            cond |= Q(pk=int(digits[4:]))
        if digits.upper().startswith("INV-") and digits[4:].isdigit():  # bill number
            cond |= Q(order_id=int(digits[4:]))
        qs = qs.filter(cond)
    if fulfilment:
        qs = qs.filter(fulfilment=fulfilment)
    if warranty == "pending":  # not started yet (waiting for delivery)
        qs = qs.filter(warranty__start_date__isnull=True)
    elif warranty == "active":
        from django.utils import timezone
        qs = qs.filter(warranty__end_date__gte=timezone.localdate())
    elif warranty == "expired":
        from django.utils import timezone
        qs = qs.filter(warranty__end_date__lt=timezone.localdate())
    if partner:
        qs = qs.filter(retailer_id=partner) if org.is_manufacturer else qs.filter(product__manufacturer_id=partner)

    from accounts.models import Organization
    # options for the partner filter dropdown
    if org.is_manufacturer:
        partners = Organization.objects.filter(sales__product__manufacturer=org).distinct().order_by("name")
    else:
        partners = Organization.objects.filter(products__sales__retailer=org).distinct().order_by("name")
    return render(request, "sales/list.html", {"page_obj": paginate(request, qs), "q": q, "fulfilment": fulfilment,
                                               "warranty": warranty, "partner": partner, "partners": partners})


@business_required
def sale_detail(request, pk):
    sale = get_sale_for_request(request, pk)
    # deliveries belong to the bill (all its units travel together)
    deliveries = (sale.order.deliveries.select_related("contact").order_by("-created_at")
                  if sale.order_id else Delivery.objects.none())
    claims = sale.warranty.claims.all()
    # riders list only for the shop (manufacturer can't dispatch)
    contacts = DeliveryContact.objects.filter(retailer=sale.retailer, is_active=True) if request.org.is_retailer else None
    return render(request, "sales/detail.html", {"sale": sale, "deliveries": deliveries, "claims": claims,
                                                 "open_delivery": deliveries.filter(status__in=Delivery.OPEN_STATUSES).first(),
                                                 "contacts": contacts})


@retailer_required
def receipt(request, pk):
    """Print one unit's warranty card or QR sticker. The bill itself is printed per order."""
    sale = get_object_or_404(Sale.objects.select_related("product__manufacturer", "customer", "warranty", "retailer"), pk=pk, retailer=request.org)
    # Print toolbar (Figma "Print toolbar"): Warranty card | QR sticker | Bill.
    doc = request.GET.get("doc", "card")
    if doc == "receipt" and sale.order_id:
        return redirect("sales:order_bill", pk=sale.order_id)
    if doc not in ("card", "sticker"):
        doc = "card"
    return render(request, "sales/receipt.html", {"sale": sale, "doc": doc})


@business_required
def document(request, pk, kind, fmt):
    """
    Download a printable document for a sale:
        kind = card | sticker | qr      fmt = png | pdf
    Permission is checked with get_sale_for_request() before anything is generated.
    `?inline=1` shows the file in the browser (used for previews) instead of downloading it.
    """
    sale = get_sale_for_request(request, pk)
    # (kind, fmt) -> (function that builds the bytes, MIME type)
    makers = {
        ("card", "png"): (documents.warranty_card_png, "image/png"),
        ("card", "pdf"): (documents.warranty_card_pdf, "application/pdf"),
        ("sticker", "png"): (documents.sticker_png, "image/png"),
        ("sticker", "pdf"): (documents.sticker_pdf, "application/pdf"),
        ("qr", "png"): (documents.qr_png_bytes, "image/png"),
    }
    if (kind, fmt) not in makers:
        raise Http404
    maker, content_type = makers[(kind, fmt)]
    response = HttpResponse(maker(sale), content_type=content_type)  # generated on the fly, not stored
    disposition = "inline" if request.GET.get("inline") else "attachment"
    response["Content-Disposition"] = f'{disposition}; filename="claimbridge-{kind}-{sale.unit_id}.{fmt}"'
    response["Cache-Control"] = "private, no-store"  # don't cache customer documents
    return response


@retailer_required
def customer_list(request):
    """The retailer's own customers (one row per CNIC)."""
    from .models import Customer
    qs = Customer.objects.filter(retailer=request.org)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(full_name__icontains=q) | Q(mobile__icontains=q.replace(" ", "")) | Q(email__icontains=q))
    from django.db.models import Count, Max
    # annotate = add computed columns (like $group in a Mongo aggregate)
    qs = qs.annotate(sale_count=Count("sales"), last_purchase=Max("sales__created_at")).order_by("-last_purchase")
    return render(request, "sales/customers.html", {"page_obj": paginate(request, qs), "q": q})

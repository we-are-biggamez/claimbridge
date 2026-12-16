"""
Sales views: the POS, sale history, sale details, receipts and document downloads.

Who can see a sale?
  * the RETAILER that made it (full details, including customer contact data)
  * the MANUFACTURER of the product (customer name only: no CNIC, phone, email
    or address, as required by PRD FR-06)
Anyone else gets "404 Not Found" (see get_sale_for_request()).
"""

from django.contrib import messages
from django.db.models import Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET

from accounts.models import is_approved_partner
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
from .models import Sale


def get_sale_for_request(request, pk):
    """Return the sale if the current business may see it, otherwise raise 404."""
    org = request.org
    qs = Sale.objects.select_related("product__manufacturer", "product__category", "retailer", "customer", "warranty", "sold_by")
    if org.is_retailer:
        return get_object_or_404(qs, pk=pk, retailer=org)
    return get_object_or_404(qs, pk=pk, product__manufacturer=org)


# ---------------------------------------------------------------------------
# Point of sale
# ---------------------------------------------------------------------------
@retailer_required
def pos(request):
    """Register a single-unit sale (PRD FR-03)."""
    org = request.org
    initial = {}
    if request.GET.get("manufacturer"):
        initial["manufacturer"] = request.GET["manufacturer"]
    form = POSForm(request.POST or None, retailer=org, initial=initial)

    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            sale, created = services.register_sale(
                retailer=org, user=request.user, product=d["product_obj"],
                customer_data={"full_name": d["full_name"], "mobile": d["mobile"], "email": d.get("email", ""), "cnic": d["cnic"]},
                sale_data=d, idempotency_key=d["idempotency_key"],
            )
        except services.SaleError as exc:
            form.add_error(None, str(exc))
        else:
            if not created:
                messages.info(request, "This sale was already registered; showing the existing record.")
                return redirect("sales:success", pk=sale.pk)
            _after_sale(request, sale, d)
            return redirect("sales:success", pk=sale.pk)

    has_partners = approved_manufacturers(org).exists()
    return render(request, "sales/pos.html", {"form": form, "has_partners": has_partners,
                                              "sku_prefill": request.POST.get("sku_query") or request.GET.get("sku", "")})


def _after_sale(request, sale, data):
    """
    Work done AFTER the sale transaction committed: dispatching the delivery SMS
    and emailing the warranty. Failures here never undo the sale; they are shown
    as warnings and the delivery stays Pending for a retry.
    """
    messages.success(request, f"Sale registered. Unit ID {sale.grouped_unit_id} is ready to print.")
    if sale.is_delivery:
        contact = data.get("delivery_contact")
        if not contact and data.get("new_contact_name"):
            contact, _ = DeliveryContact.objects.get_or_create(
                retailer=sale.retailer, mobile=data["new_contact_mobile"], defaults={"name": data["new_contact_name"]})
        if contact:
            delivery = sale.deliveries.get(status__in=Delivery.OPEN_STATUSES)
            result = dispatch(delivery, contact)
            if result.ok:
                messages.success(request, f"Delivery link sent to {contact.name}.")
            else:
                messages.warning(request, f"Delivery is pending: {result.error}")
    cfg = get_settings(sale.retailer)
    if sale.customer.email and cfg.send_warranty_email and cfg.email_configured:
        send_warranty_email(sale)


def send_warranty_email(sale):
    warranty = sale.warranty
    status = ("active until " + warranty.end_date.strftime("%d %b %Y")) if warranty.start_date else "provisional until delivery is verified"
    body = (f"Dear {sale.customer.full_name},\n\nThank you for buying {sale.product.name} from {sale.retailer.name}.\n"
            f"Your product ID is {sale.grouped_unit_id}. Your {warranty.duration_months}-month warranty is {status}.\n\n"
            f"View your warranty or submit a claim: {sale.public_url}\n\n{sale.retailer.name}")
    return send_email(sale.retailer, sale.customer.email, f"Your warranty for {sale.product.name}", body,
                      purpose="warranty_email", attachments=[(f"warranty-{sale.unit_id}.pdf", documents.warranty_card_pdf(sale), "application/pdf")])


@require_GET
@retailer_required
def product_lookup(request):
    """
    JSON endpoint used by static/js/pos.js.

    GET /sales/api/lookup/?manufacturer=<id>&q=<sku or barcode>
    Returns the product (exact SKU/barcode match) with this retailer's available
    stock, or a short list of suggestions for partial matches.
    """
    org = request.org
    try:
        manufacturer_id = int(request.GET.get("manufacturer", ""))
    except ValueError:
        return JsonResponse({"found": False, "message": "Select a manufacturer."}, status=400)
    q = request.GET.get("q", "").strip().upper()
    from accounts.models import Organization
    manufacturer = Organization.objects.filter(pk=manufacturer_id, role="manufacturer").first()
    if manufacturer is None or not is_approved_partner(manufacturer, org):
        return JsonResponse({"found": False, "message": "You are not connected with this manufacturer."}, status=403)
    if len(q) < 2:
        return JsonResponse({"found": False, "suggestions": []})

    stock_qs = RetailStock.objects.filter(retailer=org, product__manufacturer=manufacturer, product__is_active=True).select_related("product__category")
    exact = stock_qs.filter(Q(product__sku=q) | Q(product__barcode=q)).first()
    if exact:
        p = exact.product
        return JsonResponse({"found": True, "product": {
            "id": p.pk, "name": p.name, "model_name": p.model_name, "sku": p.sku, "available": exact.available,
            "warranty_months": p.warranty_months, "category": p.category.name if p.category else "",
            "image": p.image.url if p.image else "",
        }})
    suggestions = [{"sku": s.product.sku, "name": s.product.name, "available": s.available}
                   for s in stock_qs.filter(Q(product__sku__icontains=q) | Q(product__name__icontains=q))[:6]]
    return JsonResponse({"found": False, "suggestions": suggestions,
                         "message": "No product with this SKU or barcode in your stock from this manufacturer."})


@retailer_required
def success(request, pk):
    sale = get_object_or_404(Sale.objects.select_related("product", "customer", "warranty"), pk=pk, retailer=request.org)
    return render(request, "sales/success.html", {"sale": sale, "delivery": sale.current_delivery})


# ---------------------------------------------------------------------------
# History and details
# ---------------------------------------------------------------------------
@business_required
def sale_list(request):
    org = request.org
    qs = Sale.objects.select_related("product__manufacturer", "retailer", "customer", "warranty")
    qs = qs.filter(retailer=org) if org.is_retailer else qs.filter(product__manufacturer=org)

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
        qs = qs.filter(cond)
    if fulfilment:
        qs = qs.filter(fulfilment=fulfilment)
    if warranty == "pending":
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
    if org.is_manufacturer:
        partners = Organization.objects.filter(sales__product__manufacturer=org).distinct().order_by("name")
    else:
        partners = Organization.objects.filter(products__sales__retailer=org).distinct().order_by("name")
    return render(request, "sales/list.html", {"page_obj": paginate(request, qs), "q": q, "fulfilment": fulfilment,
                                               "warranty": warranty, "partner": partner, "partners": partners})


@business_required
def sale_detail(request, pk):
    sale = get_sale_for_request(request, pk)
    deliveries = sale.deliveries.select_related("contact").order_by("-created_at")
    claims = sale.warranty.claims.all()
    contacts = DeliveryContact.objects.filter(retailer=sale.retailer, is_active=True) if request.org.is_retailer else None
    return render(request, "sales/detail.html", {"sale": sale, "deliveries": deliveries, "claims": claims,
                                                 "open_delivery": deliveries.filter(status__in=Delivery.OPEN_STATUSES).first(),
                                                 "contacts": contacts})


@retailer_required
def receipt(request, pk):
    """Printable sale summary (no payment gateway, no tax engine)."""
    sale = get_object_or_404(Sale.objects.select_related("product__manufacturer", "customer", "warranty", "retailer"), pk=pk, retailer=request.org)
    # Print toolbar (Figma "Print toolbar"): Warranty card | QR sticker | Sale receipt.
    doc = request.GET.get("doc", "receipt")
    if doc not in ("card", "sticker", "receipt"):
        doc = "receipt"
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
    response = HttpResponse(maker(sale), content_type=content_type)
    disposition = "inline" if request.GET.get("inline") else "attachment"
    response["Content-Disposition"] = f'{disposition}; filename="claimbridge-{kind}-{sale.unit_id}.{fmt}"'
    response["Cache-Control"] = "private, no-store"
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
    qs = qs.annotate(sale_count=Count("sales"), last_purchase=Max("sales__created_at")).order_by("-last_purchase")
    return render(request, "sales/customers.html", {"page_obj": paginate(request, qs), "q": q})

"""
Warranty views for businesses.

Retailer:      warranty lookup by unit ID or CNIC (own sales only, PRD FR-06).
Manufacturer:  claim review and status updates.
Both:          claims list and claim details (each sees only claims linked to them).
"""

from django.contrib import messages
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core import ratelimit
from core.access import business_required, manufacturer_required, retailer_required
from core.identifiers import cnic_digest, normalize_cnic
from core.pagination import paginate
from sales.models import Customer, Sale

from . import services
from .forms import ClaimStatusForm
from .models import Claim


@retailer_required
def search(request):
    """
    Retailer warranty lookup. A CNIC is never searched in plain text: we normalise it,
    compute the same HMAC digest used at sale time and look for that digest ONLY
    among this retailer's customers. There is no cross-retailer search.
    """
    org = request.org
    q = request.GET.get("q", "").strip()
    customer_id = request.GET.get("customer")
    results, searched_by, error = None, None, None
    # only this shop's sales, never other retailers'
    base = Sale.objects.filter(retailer=org).select_related("product__manufacturer", "customer", "warranty")
    if customer_id:
        results = base.filter(customer_id=customer_id)
        searched_by = "customer"
    elif q:
        key = f"cnic-search:{org.pk}"
        digits = q.replace(" ", "").replace("-", "")
        if len(digits) == 12 and digits.isdigit():  # 12 digits = unit ID
            results, searched_by = base.filter(unit_id=digits), "unit"
        elif len(digits) == 13 and digits.isdigit():  # 13 digits = CNIC -> compare hashes
            if ratelimit.is_limited(key, 60):
                error = "Too many CNIC searches. Please wait a few minutes."
            else:
                ratelimit.hit(key, 600)
                results, searched_by = base.filter(customer__cnic_digest=cnic_digest(normalize_cnic(digits))), "cnic"
        else:  # anything else: name or SKU
            results, searched_by = base.filter(Q(customer__full_name__icontains=q) | Q(product__sku__iexact=q)), "text"
    customer = Customer.objects.filter(pk=customer_id, retailer=org).first() if customer_id else None
    return render(request, "warranties/search.html", {"q": q, "results": results, "searched_by": searched_by,
                                                      "error": error, "customer": customer})


@business_required
def claim_list(request):
    org = request.org
    qs = Claim.objects.select_related("warranty__sale__product", "warranty__sale__retailer", "warranty__sale__customer")
    # retailer sees claims on its sales, manufacturer sees claims on its products
    qs = qs.filter(warranty__sale__retailer=org) if org.is_retailer else qs.filter(warranty__sale__product__manufacturer=org)
    # numbers shown on the status filter tabs
    counts = {s: qs.filter(status=s).count() for s in Claim.Status.values}
    status = request.GET.get("status", "")
    if status == "open":
        qs = qs.filter(status__in=Claim.OPEN_STATUSES)
    elif status in Claim.Status.values:
        qs = qs.filter(status=status)
    q = request.GET.get("q", "").strip()
    if q:
        cond = Q(warranty__sale__unit_id=q.replace(" ", "")) | Q(issue_description__icontains=q) | Q(warranty__sale__customer__full_name__icontains=q)
        if q.upper().startswith("CLM-") and q[4:].isdigit():
            cond |= Q(pk=int(q[4:]))
        qs = qs.filter(cond)
    return render(request, "warranties/claim_list.html", {"page_obj": paginate(request, qs), "counts": counts, "status": status, "q": q})


def _claim_for(request, pk):
    # fetch a claim only if it belongs to the logged-in business, else 404
    org = request.org
    qs = Claim.objects.select_related("warranty__sale__product__manufacturer", "warranty__sale__retailer", "warranty__sale__customer")
    if org.is_retailer:
        return get_object_or_404(qs, pk=pk, warranty__sale__retailer=org)
    return get_object_or_404(qs, pk=pk, warranty__sale__product__manufacturer=org)


@business_required
def claim_detail(request, pk):
    claim = _claim_for(request, pk)
    # only the manufacturer can change status, and only while the claim is open
    form = ClaimStatusForm(claim=claim) if request.org.is_manufacturer and claim.is_open else None
    return render(request, "warranties/claim_detail.html", {"claim": claim, "sale": claim.warranty.sale, "form": form,
                                                            "events": claim.events.select_related("actor")})


@require_POST
@manufacturer_required
def claim_update(request, pk):
    claim = _claim_for(request, pk)
    form = ClaimStatusForm(request.POST, claim=claim)
    if form.is_valid():
        try:
            # business rules (allowed transitions, reason on reject) live in the service
            services.update_claim_status(claim, request.org, form.cleaned_data["status"], form.cleaned_data["note"], request.user)
            messages.success(request, f"{claim.reference} marked as {claim.get_status_display().lower()}.")
            return redirect("warranties:claim_detail", pk=pk)
        except services.ClaimError as exc:
            messages.error(request, str(exc))
    else:  # show form errors as flash messages
        for errors in form.errors.values():
            for e in errors:
                messages.error(request, e)
    return redirect("warranties:claim_detail", pk=pk)


@business_required
def claim_attachment(request, pk):
    """Serve a claim attachment only to the businesses linked to that claim (not a public media URL)."""
    claim = _claim_for(request, pk)
    if not claim.attachment:
        raise Http404
    # stream the file through Django so the access check above always runs
    return FileResponse(claim.attachment.open("rb"), as_attachment=False, filename=claim.attachment.name.rsplit("/", 1)[-1])

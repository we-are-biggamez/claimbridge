"""
Catalog views.

Manufacturer: products, categories, partner inventory, allocation, adjustment, movement history.
Retailer:     "My stock" (what has been allocated to the store and how much is left).

Every queryset is filtered by request.org, so one business can never see or
change another business's products or stock (data isolation).
"""

from django.contrib import messages
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.models import Organization, Partnership
from accounts.services import approved_manufacturers, approved_retailers
from core.access import manufacturer_required, retailer_required
from core.pagination import paginate
from sales.models import Sale

from . import services
from .forms import AdjustmentForm, AllocationForm, CategoryForm, ProductForm
from .models import Category, ProductModel, RetailStock, StockMovement


# ---------------------------------------------------------------------------
# Products
# ---------------------------------------------------------------------------
@manufacturer_required
def product_list(request):
    org = request.org
    # own products + stock totals summed across all retailers
    products = (ProductModel.objects.filter(manufacturer=org).select_related("category")
                .annotate(units_allocated=Sum("stock__allocated"), units_sold=Sum("stock__sold"),
                          units_available=Sum("stock__available"), retailer_count=Count("stock", distinct=True))
                .order_by("created_at", "id"))   # creation order, like the design
    # search + filters from the query string
    q = request.GET.get("q", "").strip()
    category = request.GET.get("category", "")
    status = request.GET.get("status", "")
    if q:
        products = products.filter(Q(name__icontains=q) | Q(sku__icontains=q) | Q(model_name__icontains=q) | Q(barcode=q))
    if category:
        products = products.filter(category_id=category)
    if status == "active":
        products = products.filter(is_active=True)
    elif status == "inactive":
        products = products.filter(is_active=False)
    view = request.GET.get("view", "grid")   # the design shows the photo grid by default
    return render(request, "catalog/product_list.html", {
        "page_obj": paginate(request, products, per_page=12 if view == "grid" else 15),
        "categories": Category.objects.filter(manufacturer=org), "q": q, "category": category,
        "status": status, "view": view, "total": ProductModel.objects.filter(manufacturer=org).count(),
    })


@manufacturer_required
def product_create(request):
    # request.FILES carries the uploaded photo (like multer's req.file)
    form = ProductForm(request.POST or None, request.FILES or None, manufacturer=request.org, initial={"warranty_months": 12})
    if request.method == "POST" and form.is_valid():
        product = form.save(commit=False)  # build the object, don't save yet
        product.manufacturer = request.org   # never trust a manufacturer id from the browser
        product.save()
        messages.success(request, f"{product.name} ({product.sku}) added to your catalog.")
        return redirect(product)  # uses product.get_absolute_url()
    return render(request, "catalog/product_form.html", {"form": form, "is_new": True})


@manufacturer_required
def product_edit(request, pk):
    product = get_object_or_404(ProductModel, pk=pk, manufacturer=request.org)  # not yours -> 404
    form = ProductForm(request.POST or None, request.FILES or None, instance=product, manufacturer=request.org)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Product updated. Warranties already issued keep their original terms.")
        return redirect(product)
    return render(request, "catalog/product_form.html", {"form": form, "product": product, "is_new": False})


@manufacturer_required
def product_detail(request, pk):
    product = get_object_or_404(ProductModel.objects.select_related("category"), pk=pk, manufacturer=request.org)
    stock = list(product.stock.select_related("retailer").order_by("retailer__name"))
    totals = product.stock.aggregate(allocated=Sum("allocated"), sold=Sum("sold"), available=Sum("available"))  # one row of SUMs
    # Show the connection status of each retailer next to its stock (Figma "Connection" column).
    links = {p.retailer_id: p for p in Partnership.objects.filter(manufacturer=request.org,
                                                                   retailer_id__in=[s.retailer_id for s in stock])}
    for s in stock:
        link = links.get(s.retailer_id)
        s.partnership_status = link.status if link else "revoked"
        s.partnership_pk = link.pk if link else None
    sales = Sale.objects.filter(product=product).select_related("retailer", "customer", "warranty")[:8]
    return render(request, "catalog/product_detail.html", {"product": product, "stock": stock, "totals": totals, "sales": sales})


@require_POST
@manufacturer_required
def product_toggle(request, pk):
    product = get_object_or_404(ProductModel, pk=pk, manufacturer=request.org)
    product.is_active = not product.is_active  # flip; products are never deleted (sales point to them)
    product.save(update_fields=["is_active", "updated_at"])
    messages.success(request, f"{product.name} is now {'active' if product.is_active else 'inactive'}.")
    return redirect(product)


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------
@manufacturer_required
def category_list(request):
    org = request.org
    form = CategoryForm(request.POST or None, manufacturer=org)
    if request.method == "POST" and form.is_valid():
        category = form.save(commit=False)
        category.manufacturer = org
        category.save()
        messages.success(request, f"Category “{category.name}” created.")
        return redirect("catalog:category_list")
    categories = Category.objects.filter(manufacturer=org).annotate(product_count=Count("products"))  # + number of products
    return render(request, "catalog/category_list.html", {"form": form, "categories": categories})


@require_POST
@manufacturer_required
def category_edit(request, pk):
    category = get_object_or_404(Category, pk=pk, manufacturer=request.org)
    form = CategoryForm(request.POST, instance=category, manufacturer=request.org)
    if form.is_valid():
        form.save()
        messages.success(request, "Category renamed.")
    else:
        messages.error(request, form.errors["name"][0])
    return redirect("catalog:category_list")


@require_POST
@manufacturer_required
def category_delete(request, pk):
    category = get_object_or_404(Category, pk=pk, manufacturer=request.org)
    if category.products.exists():  # don't orphan products
        messages.error(request, "Move or delete the products in this category first.")
    else:
        category.delete()
        messages.success(request, "Category deleted.")
    return redirect("catalog:category_list")


# ---------------------------------------------------------------------------
# Partner inventory, allocation and adjustment
# ---------------------------------------------------------------------------
@manufacturer_required
def inventory(request):
    """Each retailer's allocated / sold / available units, grouped by SKU (PRD FR-02 step 2)."""
    org = request.org
    # every retailer's stock of MY products
    stock = RetailStock.objects.filter(product__manufacturer=org).select_related("retailer", "product")
    retailer = request.GET.get("retailer", "")
    product = request.GET.get("product", "")
    if retailer:
        stock = stock.filter(retailer_id=retailer)
    if product:
        stock = stock.filter(product_id=product)
    stock = stock.order_by("product__sku", "retailer__name")
    totals = stock.aggregate(allocated=Sum("allocated"), sold=Sum("sold"), available=Sum("available"))
    retailers = Organization.objects.filter(stock__product__manufacturer=org).distinct().order_by("name")
    return render(request, "catalog/inventory.html", {
        "page_obj": paginate(request, stock, per_page=20), "totals": totals, "retailers": retailers,
        "products": ProductModel.objects.filter(manufacturer=org), "retailer": retailer, "product": product,
        "has_partners": approved_retailers(org).exists(),
    })


@manufacturer_required
def allocate(request):
    org = request.org
    initial = {"retailer": request.GET.get("retailer"), "product": request.GET.get("product")}  # pre-fill from links
    form = AllocationForm(request.POST or None, manufacturer=org, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            # locks the stock row, adds units, logs a movement
            stock = services.allocate_stock(manufacturer=org, retailer=d["retailer"], product=d["product"],
                                            quantity=d["quantity"], user=request.user, note=d["note"])
            messages.success(request, f"{d['quantity']} × {stock.product.sku} allocated to {stock.retailer.name}. "
                                      f"They now have {stock.available} available.")
            return redirect(reverse("catalog:inventory") + f"?retailer={stock.retailer_id}")
        except services.StockError as exc:
            form.add_error(None, str(exc))
    recent = StockMovement.objects.filter(stock__product__manufacturer=org, kind="allocation").select_related("stock__retailer", "stock__product")[:6]
    return render(request, "catalog/allocate.html", {"form": form, "recent": recent})


@manufacturer_required
def adjust(request, pk):
    org = request.org
    stock = get_object_or_404(RetailStock.objects.select_related("retailer", "product"), pk=pk, product__manufacturer=org)
    form = AdjustmentForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            # signed_change(): +N to add, -N to remove
            services.adjust_stock(manufacturer=org, stock=stock, change=form.signed_change(),
                                  reason=form.cleaned_data["reason"], user=request.user)
            messages.success(request, "Stock adjustment recorded.")
            return redirect(reverse("catalog:movements") + f"?retailer={stock.retailer_id}&product={stock.product_id}")
        except services.StockError as exc:
            form.add_error("quantity", str(exc))
    history = stock.movements.select_related("actor")[:10]
    return render(request, "catalog/adjust.html", {"form": form, "stock": stock, "history": history})


@manufacturer_required
def movements(request):
    org = request.org
    # full audit trail, newest first (see model Meta.ordering)
    qs = StockMovement.objects.filter(stock__product__manufacturer=org).select_related("stock__retailer", "stock__product", "actor")
    retailer, product, kind = request.GET.get("retailer", ""), request.GET.get("product", ""), request.GET.get("kind", "")
    if retailer:
        qs = qs.filter(stock__retailer_id=retailer)
    if product:
        qs = qs.filter(stock__product_id=product)
    if kind:
        qs = qs.filter(kind=kind)
    retailers = Organization.objects.filter(stock__product__manufacturer=org).distinct().order_by("name")
    return render(request, "catalog/movements.html", {
        "page_obj": paginate(request, qs, per_page=20), "retailers": retailers,
        "products": ProductModel.objects.filter(manufacturer=org), "retailer": retailer, "product": product,
        "kind": kind, "kinds": StockMovement.Kind.choices,
    })


# ---------------------------------------------------------------------------
# Retailer stock
# ---------------------------------------------------------------------------
@retailer_required
def stock(request):
    org = request.org
    # the shop's own stock rows
    qs = RetailStock.objects.filter(retailer=org).select_related("product__manufacturer", "product__category")
    manufacturer = request.GET.get("manufacturer", "")
    q = request.GET.get("q", "").strip()
    availability = request.GET.get("availability", "")
    if manufacturer:
        qs = qs.filter(product__manufacturer_id=manufacturer)
    if q:
        qs = qs.filter(Q(product__name__icontains=q) | Q(product__sku__icontains=q) | Q(product__model_name__icontains=q))
    if availability == "in":
        qs = qs.filter(available__gt=0)
    elif availability == "out":
        qs = qs.filter(available=0)
    totals = RetailStock.objects.filter(retailer=org).aggregate(allocated=Sum("allocated"), sold=Sum("sold"), available=Sum("available"))
    manufacturers = Organization.objects.filter(products__stock__retailer=org).distinct().order_by("name")
    approved_ids = set(approved_manufacturers(org).values_list("pk", flat=True))
    page_obj = paginate(request, qs.order_by("product__manufacturer__name", "product__sku"), per_page=20)
    for row in page_obj:  # show the 'Sell' button only when a sale is possible
        row.can_sell = row.product.manufacturer_id in approved_ids and row.product.is_active and row.available > 0
    return render(request, "catalog/stock.html", {"page_obj": page_obj, "totals": totals, "manufacturers": manufacturers,
                                                  "manufacturer": manufacturer, "q": q, "availability": availability})

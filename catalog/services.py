"""
Stock allocation and adjustment (PRD FR-02).

Allocate  manufacturer sends N physical units to an APPROVED retailer partner.
Adjust    manufacturer corrects the quantity (+ or -) with a written reason.
          Available stock can never go below zero.

Both functions lock the RetailStock row and write a StockMovement history line
inside a transaction, so the counters and the history always agree.
"""

from django.db import transaction

from accounts.models import is_approved_partner

from .models import RetailStock, StockMovement


class StockError(Exception):
    """A stock rule was broken. The message is shown to the manufacturer."""


def allocate_stock(*, manufacturer, retailer, product, quantity, user, note=""):
    # validate first, then change stock inside a transaction
    if product.manufacturer_id != manufacturer.pk:
        raise StockError("You can only allocate your own products.")
    if not product.is_active:
        raise StockError("Inactive products cannot be allocated.")
    if not is_approved_partner(manufacturer, retailer):
        raise StockError("Stock can only be allocated to approved retail partners.")
    if quantity <= 0:
        raise StockError("Quantity must be at least 1.")

    with transaction.atomic():
        stock, _ = RetailStock.objects.select_for_update().get_or_create(retailer=retailer, product=product)
        # get_or_create + select_for_update: re-read the row with a lock if it already existed
        stock = RetailStock.objects.select_for_update().get(pk=stock.pk)
        stock.allocated += quantity  # total ever supplied
        stock.available += quantity  # what the shop can still sell
        stock.save(update_fields=["allocated", "available", "updated_at"])
        StockMovement.objects.create(stock=stock, kind=StockMovement.Kind.ALLOCATION, quantity=quantity,
                                     available_after=stock.available, actor=user,
                                     unit_price=product.trade_price,   # value of the supplied units
                                     reason=note or "Stock received by retailer")
    return stock


def adjust_stock(*, manufacturer, stock, change, reason, user):
    """
    Correct a retailer's stock by `change` units (negative to reduce).

    Adjustments change `allocated` (what was supplied), so the rule
    available = allocated - sold stays true.
    """
    if stock.product.manufacturer_id != manufacturer.pk:
        raise StockError("You can only adjust stock of your own products.")
    if change == 0:
        raise StockError("Enter a non-zero quantity.")
    if not reason.strip():
        raise StockError("A reason is required for every adjustment.")

    with transaction.atomic():
        stock = RetailStock.objects.select_for_update().get(pk=stock.pk)  # lock the row
        if stock.available + change < 0:
            raise StockError(f"Cannot reduce below zero: only {stock.available} available.")
        stock.allocated += change
        stock.available += change
        stock.save(update_fields=["allocated", "available", "updated_at"])
        StockMovement.objects.create(stock=stock, kind=StockMovement.Kind.ADJUSTMENT, quantity=change,
                                     available_after=stock.available, actor=user, reason=reason.strip())
    return stock

"""
Point-of-sale business logic: one checkout (a bill) with one or more units (PRD FR-03).

register_order() is the most important function in ClaimBridge. The cart can hold
several products and several units of each. In ONE database transaction it:

  1. checks every product is active and from an APPROVED manufacturer partner
  2. locks the retailer's stock rows (SELECT ... FOR UPDATE) and checks there is enough
  3. creates or updates the retailer's Customer (CNIC stored only as an HMAC digest)
  4. creates the Order (the bill) with its totals
  5. for EVERY unit: a Sale with its own random 12-digit unit ID, a StockMovement
     line and a Warranty (snapshot of the product's warranty terms)
     - store pickup  -> warranties are activated immediately
     - home delivery -> warranties stay PENDING until the customer's OTP confirms handover
  6. creates one Delivery for the whole order when home delivery was chosen

If ANY step fails, the database rolls everything back: there can never be a sale
without a warranty, or stock that was reduced without a sale.

Prices: each unit stores selling_price (what the customer paid) and unit_cost
(the product's price to retailer at that moment), so profit = price - cost.
"""

import secrets
from collections import OrderedDict
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import is_approved_partner
from catalog.models import RetailStock, StockMovement
from django.core.exceptions import ValidationError

from core.identifiers import cnic_digest, normalize_cnic
from deliveries.models import Delivery
from warranties.models import Warranty

from .models import Customer, Order, Sale

MAX_UNITS_PER_ORDER = 50   # keeps one bill (and its printable cards) a sensible size


class SaleError(Exception):
    """A business rule stopped the sale. The message is safe to show to the retailer."""


def generate_unit_id() -> str:
    """
    A random 12-digit number that never starts with 0 (100000000000 – 999999999999).

    `secrets` uses the operating system's cryptographically secure random generator,
    so IDs cannot be predicted or enumerated by guessing the "next" number.
    Uniqueness is NOT guaranteed by randomness alone: the database UNIQUE index on
    Sale.unit_id is the real guarantee, and _create_sale_with_unique_id() retries on conflict.
    """
    return str(10 ** 11 + secrets.randbelow(9 * 10 ** 11))


def _create_sale_with_unique_id(**fields) -> Sale:
    """
    Insert the Sale, retrying with a new random ID if the database reports a duplicate.

    Each try runs inside a SAVEPOINT (a nested transaction.atomic()) so that a failed
    insert does not abort the outer sale transaction. With 900 billion possible IDs a
    collision is extremely rare, but the code handles it correctly anyway.
    """
    for _ in range(10):
        try:
            with transaction.atomic():
                return Sale.objects.create(unit_id=generate_unit_id(), **fields)
        except IntegrityError as exc:
            if "unit_id" not in str(exc):
                raise  # some other constraint failed (e.g. idempotency key) -> let the caller handle it
    raise SaleError("Could not generate a unique product ID. Please try again.")


def register_order(*, retailer, user, items, customer_data, order_data, idempotency_key) -> tuple[Order, bool]:
    """
    Register one checkout. Returns (order, created).

    items: list of {"product": ProductModel, "qty": int, "price": Decimal}
           (price = selling price for ONE unit; the same product may appear once per price)
    `created` is False when the same POS form was submitted twice.
    """
    existing = Order.objects.filter(idempotency_key=idempotency_key, retailer=retailer).first()
    if existing:  # double submit -> return the bill we already made
        return existing, False

    if not items:
        raise SaleError("Add at least one product to the cart.")
    total_units = sum(int(i["qty"]) for i in items)
    if total_units > MAX_UNITS_PER_ORDER:
        raise SaleError(f"One bill can hold at most {MAX_UNITS_PER_ORDER} units. Split the sale into two bills.")

    # Always work with the 13 bare digits, whatever format the caller passed
    # ("35202-1234567-1" or "3520212345671"), so the stored digest always matches
    # what the customer types later in the portal.
    try:
        cnic = normalize_cnic(customer_data["cnic"])
    except ValidationError:
        raise SaleError("Enter a valid 13-digit CNIC.")

    # how many units of each product the cart needs in total
    needed = OrderedDict()
    for item in items:
        product, qty, price = item["product"], int(item["qty"]), Decimal(item["price"])
        if qty < 1:
            raise SaleError("Quantity must be at least 1.")
        if price < 0:
            raise SaleError("Price cannot be negative.")
        if not product.is_active:
            raise SaleError(f"{product.name} is no longer active in the manufacturer's catalog.")
        if not is_approved_partner(product.manufacturer, retailer):
            raise SaleError(f"You do not have an approved connection with {product.manufacturer.name}.")
        needed[product.pk] = needed.get(product.pk, 0) + qty

    is_delivery = order_data["fulfilment"] == Sale.Fulfilment.DELIVERY
    try:
        with transaction.atomic():
            # --- 1. lock and check stock (ordered by id so two checkouts never deadlock) ---------
            stock_rows = {s.product_id: s for s in RetailStock.objects.select_for_update()
                          .filter(retailer=retailer, product_id__in=needed).order_by("id")}
            for product_id, qty in needed.items():
                stock = stock_rows.get(product_id)
                if stock is None or stock.available < qty:
                    name = next(i["product"].name for i in items if i["product"].pk == product_id)
                    left = stock.available if stock else 0
                    if left == 0:
                        raise SaleError(f"{name} is out of stock.")
                    raise SaleError(f"Not enough stock for {name}: {left} available, {qty} in the cart.")

            # --- 2. customer (one record per retailer + CNIC) ---------------------------------
            customer, _ = Customer.objects.update_or_create(
                retailer=retailer, cnic_digest=cnic_digest(cnic),
                defaults={
                    "full_name": customer_data["full_name"],
                    "mobile": customer_data["mobile"],
                    "email": customer_data.get("email", ""),
                    "cnic_last4": cnic[-4:],
                    "consent_at": timezone.now(),
                },
            )

            # --- 3. the bill ------------------------------------------------------------------
            order = Order.objects.create(
                retailer=retailer, customer=customer, sold_by=user,
                payment_method=order_data["payment_method"],
                payment_reference=order_data.get("payment_reference", ""),
                fulfilment=order_data["fulfilment"],
                delivery_address=order_data.get("delivery_address", "") if is_delivery else "",
                map_link=order_data.get("map_link", "") if is_delivery else "",
                idempotency_key=idempotency_key,
            )

            # --- 4. one Sale + stock line + warranty per unit ----------------------------------
            total_amount = total_cost = Decimal("0")
            n = 0
            for item in items:
                product, price = item["product"], Decimal(item["price"])
                stock = stock_rows[product.pk]
                for _ in range(int(item["qty"])):
                    n += 1
                    stock.available -= 1
                    stock.sold += 1
                    sale = _create_sale_with_unique_id(
                        order=order, retailer=retailer, product=product, customer=customer, sold_by=user,
                        selling_price=price, unit_cost=product.trade_price,
                        payment_method=order.payment_method, payment_reference=order.payment_reference,
                        fulfilment=order.fulfilment, delivery_address=order.delivery_address,
                        map_link=order.map_link,
                        idempotency_key=f"{idempotency_key}-{n}",   # each unit row needs its own key
                    )
                    StockMovement.objects.create(stock=stock, kind=StockMovement.Kind.SALE, quantity=-1,
                                                 available_after=stock.available, actor=user, sale=sale,
                                                 reason=f"Sale {sale.unit_id} ({order.reference})")
                    warranty = Warranty.objects.create(  # snapshot of the terms at sale time
                        sale=sale, product_name=product.name, model_name=product.model_name, sku=product.sku,
                        duration_months=product.warranty_months, coverage_terms=product.coverage_terms,
                    )
                    if not is_delivery:
                        warranty.activate(timezone.localdate())   # pickup: coverage starts today
                    total_amount += price
                    total_cost += product.trade_price
            for stock in stock_rows.values():
                stock.save(update_fields=["available", "sold", "updated_at"])

            order.total_amount, order.total_cost = total_amount, total_cost
            order.save(update_fields=["total_amount", "total_cost"])

            # --- 5. one delivery for the whole bill (dispatched after the transaction) ----------
            if is_delivery:
                Delivery.objects.create(order=order, address=order.delivery_address, map_link=order.map_link)
    except IntegrityError as exc:
        # Two identical submissions raced each other: return the one that won.
        if "idempotency_key" in str(exc):
            existing = Order.objects.filter(idempotency_key=idempotency_key, retailer=retailer).first()
            if existing:
                return existing, False
        if "stock_available_not_negative" in str(exc):
            raise SaleError("This product is out of stock.")
        raise
    return order, True


def register_sale(*, retailer, user, product, customer_data, sale_data, idempotency_key) -> tuple[Sale, bool]:
    """
    Shortcut for a one-unit bill. Returns (sale, created).
    Used by tests and anywhere a single unit is sold.
    """
    order, created = register_order(
        retailer=retailer, user=user,
        items=[{"product": product, "qty": 1, "price": sale_data["selling_price"]}],
        customer_data=customer_data, order_data=sale_data, idempotency_key=idempotency_key)
    return order.sales.order_by("id").first(), created

"""
Point-of-sale business logic: registering one sold unit (PRD FR-03).

register_sale() is the most important function in ClaimBridge. In ONE database
transaction it:

  1. checks the retailer still has an APPROVED partnership with the manufacturer
  2. locks the retailer's stock row (SELECT ... FOR UPDATE) and checks available > 0
  3. decreases available stock by 1 and increases sold by 1
  4. creates or updates the retailer's Customer (CNIC stored only as an HMAC digest)
  5. creates the Sale with a random, globally unique 12-digit unit ID
  6. writes a StockMovement history line
  7. creates the Warranty (a snapshot of the product's warranty terms)
     - store pickup  -> warranty is activated immediately
     - home delivery -> warranty stays PENDING until the customer's OTP confirms handover
  8. creates a Delivery record when home delivery was chosen

If ANY step fails, the database rolls everything back: there can never be a sale
without a warranty, or stock that was reduced without a sale.
"""

import secrets

from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import is_approved_partner
from catalog.models import RetailStock, StockMovement
from django.core.exceptions import ValidationError

from core.identifiers import cnic_digest, normalize_cnic
from deliveries.models import Delivery
from warranties.models import Warranty

from .models import Customer, Sale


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


def register_sale(*, retailer, user, product, customer_data, sale_data, idempotency_key) -> tuple[Sale, bool]:
    """
    Register one unit sale. Returns (sale, created).

    `created` is False when the same POS form was submitted twice: the existing sale
    is returned instead of creating a duplicate.
    """
    existing = Sale.objects.filter(idempotency_key=idempotency_key, retailer=retailer).first()
    if existing:
        return existing, False

    # Always work with the 13 bare digits, whatever format the caller passed
    # ("35202-1234567-1" or "3520212345671"), so the stored digest always matches
    # what the customer types later in the portal.
    try:
        cnic = normalize_cnic(customer_data["cnic"])
    except ValidationError:
        raise SaleError("Enter a valid 13-digit CNIC.")

    if not product.is_active:
        raise SaleError("This product is no longer active in the manufacturer's catalog.")
    if not is_approved_partner(product.manufacturer, retailer):
        raise SaleError("You do not have an approved connection with this manufacturer.")

    try:
        with transaction.atomic():
            # --- 1. lock and check stock ---------------------------------------------------
            stock = (RetailStock.objects.select_for_update()
                     .filter(retailer=retailer, product=product).first())
            if stock is None or stock.available <= 0:
                raise SaleError("This product is out of stock. Ask the manufacturer for a new allocation.")
            stock.available -= 1
            stock.sold += 1
            stock.save(update_fields=["available", "sold", "updated_at"])

            # --- 2. customer (one record per retailer + CNIC) -------------------------------
            digest = cnic_digest(cnic)
            customer, _ = Customer.objects.update_or_create(
                retailer=retailer, cnic_digest=digest,
                defaults={
                    "full_name": customer_data["full_name"],
                    "mobile": customer_data["mobile"],
                    "email": customer_data.get("email", ""),
                    "cnic_last4": cnic[-4:],
                    "consent_at": timezone.now(),
                },
            )

            # --- 3. the sale itself with its unique 12-digit ID --------------------------------
            is_delivery = sale_data["fulfilment"] == Sale.Fulfilment.DELIVERY
            sale = _create_sale_with_unique_id(
                retailer=retailer, product=product, customer=customer, sold_by=user,
                selling_price=sale_data["selling_price"],
                payment_method=sale_data["payment_method"],
                payment_reference=sale_data.get("payment_reference", ""),
                fulfilment=sale_data["fulfilment"],
                delivery_address=sale_data.get("delivery_address", "") if is_delivery else "",
                map_link=sale_data.get("map_link", "") if is_delivery else "",
                idempotency_key=idempotency_key,
            )

            StockMovement.objects.create(stock=stock, kind=StockMovement.Kind.SALE, quantity=-1,
                                         available_after=stock.available, actor=user, sale=sale,
                                         reason=f"Sale {sale.unit_id}")

            # --- 4. warranty snapshot ------------------------------------------------------------
            warranty = Warranty.objects.create(
                sale=sale, product_name=product.name, model_name=product.model_name, sku=product.sku,
                duration_months=product.warranty_months, coverage_terms=product.coverage_terms,
            )
            if not is_delivery:
                warranty.activate(timezone.localdate())   # pickup: coverage starts today

            # --- 5. delivery record (dispatched separately, after the transaction) -------------
            if is_delivery:
                Delivery.objects.create(sale=sale, address=sale.delivery_address, map_link=sale.map_link)
    except IntegrityError as exc:
        # Two identical submissions raced each other: return the one that won.
        if "idempotency_key" in str(exc):
            existing = Sale.objects.filter(idempotency_key=idempotency_key, retailer=retailer).first()
            if existing:
                return existing, False
        if "stock_available_not_negative" in str(exc):
            raise SaleError("This product is out of stock.")
        raise
    return sale, True

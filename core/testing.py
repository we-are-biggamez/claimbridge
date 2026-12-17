"""
Shared helpers for the automated test suite.

Every test module builds the same small "world" with make_world():

    Nova Appliances (manufacturer)  --approved-->  City Electronics (retailer)
    Crescent Cooling (manufacturer)     (no connection)
    Other Mart (retailer)               (no connection)

    Nova Pedestal Fan, SKU NOV-FAN-01, 20 units allocated to City Electronics.

Tests run against a throw-away PostgreSQL test database that Django creates
and deletes automatically, so they never touch real data.
"""

from decimal import Decimal
from types import SimpleNamespace

from accounts.models import Organization, Partnership, User
from catalog.models import Category, ProductModel
from catalog.services import allocate_stock
from sales.services import register_sale

PASSWORD = "Str0ng-Test-Pass!"
CNIC = "35202-1234567-1"


def make_user(email, name="Test User", verified=True):
    return User.objects.create_user(email=email, password=PASSWORD, full_name=name, email_verified=verified)


def make_org(email, role, name, **extra):
    return Organization.objects.create(owner=make_user(email, f"Owner of {name}"), role=role, name=name,
                                       contact_email=email, phone="+923001234567", city="Lahore", **extra)


def make_world(stock=20):
    """Create organisations, an approved partnership, a product and stock. Returns a namespace."""
    nova = make_org("owner@nova.test", Organization.Role.MANUFACTURER, "Nova Appliances",
                    support_phone="+923111668200", support_email="support@nova.test")
    crescent = make_org("owner@crescent.test", Organization.Role.MANUFACTURER, "Crescent Cooling")
    city = make_org("owner@city.test", Organization.Role.RETAILER, "City Electronics")
    other = make_org("owner@othermart.test", Organization.Role.RETAILER, "Other Mart")

    partnership = Partnership.objects.create(manufacturer=nova, retailer=city)
    partnership.mark(Partnership.Status.APPROVED, "")

    fans = Category.objects.create(manufacturer=nova, name="Fans")
    fan = ProductModel.objects.create(manufacturer=nova, category=fans, name="Nova Pedestal Fan",
                                      model_name="NPF-18 Breeze", sku="NOV-FAN-01", warranty_months=12,
                                      trade_price=Decimal("15000"), retail_price=Decimal("18500"),
                                      coverage_terms="Motor and parts for 12 months.")
    # Messaging is simulated during tests (MESSAGING_MODE != "live"), but the retailer
    # still needs an SMS key saved, exactly like a real retailer would.
    from integrations.models import RetailerMessagingSettings
    messaging = RetailerMessagingSettings(retailer=city)
    messaging.set_sms_api_key("test-sms-key")
    messaging.save()

    stock_row = None
    if stock:
        stock_row = allocate_stock(manufacturer=nova, retailer=city, product=fan, quantity=stock, user=nova.owner)
    return SimpleNamespace(nova=nova, crescent=crescent, city=city, other=other, partnership=partnership,
                           fan=fan, stock=stock_row, category=fans)


def sell(world, key="k1", fulfilment="pickup", email="ahmed@example.com", cnic=CNIC, retailer=None):
    """Register one sale of the demo fan through the real service function."""
    retailer = retailer or world.city
    return register_sale(
        retailer=retailer, user=retailer.owner, product=world.fan,
        customer_data={"full_name": "Ahmed Khan", "mobile": "+923001112233", "email": email, "cnic": cnic},
        sale_data={"selling_price": Decimal("18500"), "payment_method": "cash", "fulfilment": fulfilment,
                   "delivery_address": "House 1, Street 2, Lahore" if fulfilment == "delivery" else "",
                   "map_link": ""},
        idempotency_key=key,
    )

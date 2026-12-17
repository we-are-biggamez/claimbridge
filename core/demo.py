"""
Cleanup of the old demonstration data, used by `manage.py remove_demo`.

Every demo account uses an email on the reserved ".example" domain, which can
never belong to a real mailbox. That is how demo data is told apart from real
businesses: anything owned by a ".example" user is demo data, nothing else is.
"""

from django.db import transaction

from accounts.models import Organization, User
from deliveries.models import Delivery
from sales.models import Order, Customer, Sale
from warranties.models import Claim

DEMO_DOMAIN = ".example"


def demo_summary():
    """Count what `remove_demo_data()` would delete, without deleting anything."""
    orgs = Organization.objects.filter(owner__email__endswith=DEMO_DOMAIN)
    sales = Sale.objects.filter(retailer__in=orgs)
    return {
        "businesses": orgs.count(),
        "users": User.objects.filter(email__endswith=DEMO_DOMAIN).count(),
        "sales": sales.count(),
        "claims": Claim.objects.filter(warranty__sale__in=sales).count(),
        # Real retailers' sales of demo products block the removal (see below).
        "real_sales_of_demo_products": Sale.objects.filter(product__manufacturer__in=orgs).exclude(retailer__in=orgs).count(),
    }


@transaction.atomic
def remove_demo_data():
    """
    Delete every demo business and everything it owns, in dependency order.
    Sales, customers and claims are PROTECTed against accidental deletion, so
    they are removed explicitly first. Real businesses are never touched.
    """
    orgs = Organization.objects.filter(owner__email__endswith=DEMO_DOMAIN)
    if Sale.objects.filter(product__manufacturer__in=orgs).exclude(retailer__in=orgs).exists():
        raise ValueError(
            "A real retailer has sold a product of a demo manufacturer. "
            "Those sales are real records, so the demo data was not removed."
        )
    sales = Sale.objects.filter(retailer__in=orgs)
    Claim.objects.filter(warranty__sale__in=sales).delete()
    orders = Order.objects.filter(retailer__in=orgs)
    Delivery.objects.filter(order__in=orders).delete()
    sales.delete()
    orders.delete()
    Customer.objects.filter(retailer__in=orgs).delete()
    orgs.delete()
    User.objects.filter(email__endswith=DEMO_DOMAIN).delete()

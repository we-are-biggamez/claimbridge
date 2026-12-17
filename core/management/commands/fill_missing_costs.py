"""
`python manage.py fill_missing_costs` gives old sales a cost price.

Sales registered before products had prices store unit_cost = 0, which makes
the shop's profit look too high. This copies each product's CURRENT price to
retailer into those sales. Without --yes it only shows what would change.
Sales that already have a cost are never touched.
"""

from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Count

from sales.models import Order, Sale


class Command(BaseCommand):
    help = "Set unit_cost on old sales (cost 0) from the product's current price to retailer."

    def add_arguments(self, parser):
        parser.add_argument("--yes", action="store_true", help="Really update. Without it, only a summary is shown.")

    def handle(self, *args, **options):
        missing = Sale.objects.filter(unit_cost=0, product__trade_price__gt=0)
        rows = missing.values("product__name", "product__trade_price").annotate(n=Count("id")).order_by("product__name")
        if not rows:
            self.stdout.write(self.style.SUCCESS("Every sale already has a cost (or its product has no price yet)."))
            return
        for r in rows:
            self.stdout.write(f"  {r['product__name']}: {r['n']} sale(s) -> cost PKR {r['product__trade_price']}")
        if not options["yes"]:
            self.stdout.write(self.style.WARNING("Nothing changed. Run again with --yes to update these sales."))
            return
        with transaction.atomic():
            order_ids = set(missing.values_list("order_id", flat=True))
            for sale in missing.select_related("product"):
                sale.unit_cost = sale.product.trade_price
                sale.save(update_fields=["unit_cost"])
            # keep each bill's total cost equal to the sum of its units
            for order in Order.objects.filter(pk__in=order_ids):
                order.total_cost = sum(s.unit_cost for s in order.sales.all())
                order.save(update_fields=["total_cost"])
        self.stdout.write(self.style.SUCCESS("Old sales updated. Profit figures now use these costs."))

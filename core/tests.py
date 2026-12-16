"""Tests for the go-live tool `remove_demo`."""

from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from accounts.models import Organization, User
from catalog.models import ProductModel
from core.testing import make_org, make_world, sell
from sales.models import Sale


class RemoveDemoTests(TestCase):
    def test_remove_demo_deletes_only_demo_data(self):
        world = make_world()
        real_sale = sell(world)[0]   # register_sale returns (sale, created)
        # An old demo business: owner on the reserved .example domain, with a product.
        demo = make_org("owner@demo-brand.example", Organization.Role.MANUFACTURER, "Demo Brand")
        ProductModel.objects.create(manufacturer=demo, name="Demo Fan", model_name="D-1", sku="DEMO-1",
                                    warranty_months=12, coverage_terms="Demo")

        # Without --yes nothing is deleted.
        out = StringIO()
        call_command("remove_demo", stdout=out)
        self.assertIn("Nothing deleted", out.getvalue())
        self.assertTrue(User.objects.filter(email__endswith=".example").exists())

        call_command("remove_demo", yes=True, stdout=StringIO())
        self.assertFalse(User.objects.filter(email__endswith=".example").exists())
        self.assertFalse(ProductModel.objects.filter(sku="DEMO-1").exists())
        # The real businesses and their sale are untouched.
        self.assertTrue(Sale.objects.filter(pk=real_sale.pk).exists())
        self.assertEqual(Organization.objects.filter(owner__email__endswith=".test").count(), 4)

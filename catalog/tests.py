"""
Tests for products, SKUs and stock allocation/adjustment (PRD FR-02).

Run with:  python manage.py test catalog
"""

from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from accounts.models import Partnership
from catalog.models import ProductModel, RetailStock, StockMovement
from catalog.services import StockError, adjust_stock, allocate_stock
from core.testing import PASSWORD, make_world


class StockTests(TestCase):
    def setUp(self):
        self.w = make_world(stock=20)

    def test_allocation_sets_allocated_and_available_and_logs_movement(self):
        self.assertEqual((self.w.stock.allocated, self.w.stock.sold, self.w.stock.available), (20, 0, 20))
        allocate_stock(manufacturer=self.w.nova, retailer=self.w.city, product=self.w.fan, quantity=5, user=None)
        stock = RetailStock.objects.get(pk=self.w.stock.pk)
        self.assertEqual((stock.allocated, stock.available), (25, 25))
        self.assertEqual(StockMovement.objects.filter(stock=stock, kind="allocation").count(), 2)
        # each allocation remembers the price to retailer at that moment
        movement = StockMovement.objects.filter(stock=stock, kind="allocation").latest("id")
        self.assertEqual((movement.unit_price, movement.value), (Decimal("15000"), Decimal("75000")))

    def test_retail_price_cannot_be_below_price_to_retailer(self):
        from catalog.forms import ProductForm
        form = ProductForm(data={"name": "Fan 2", "sku": "NOV-FAN-02", "warranty_months": 12,
                                 "trade_price": "20000", "retail_price": "18000"}, manufacturer=self.w.nova)
        self.assertFalse(form.is_valid())
        self.assertIn("retail_price", form.errors)

    def test_cannot_allocate_to_unapproved_retailer(self):
        with self.assertRaises(StockError):
            allocate_stock(manufacturer=self.w.nova, retailer=self.w.other, product=self.w.fan, quantity=5, user=None)

    def test_cannot_allocate_another_manufacturers_product(self):
        with self.assertRaises(StockError):
            allocate_stock(manufacturer=self.w.crescent, retailer=self.w.city, product=self.w.fan, quantity=5, user=None)

    def test_adjustment_needs_reason_and_cannot_go_below_zero(self):
        with self.assertRaises(StockError):
            adjust_stock(manufacturer=self.w.nova, stock=self.w.stock, change=-2, reason="", user=None)
        with self.assertRaises(StockError):
            adjust_stock(manufacturer=self.w.nova, stock=self.w.stock, change=-21, reason="Damaged", user=None)
        stock = adjust_stock(manufacturer=self.w.nova, stock=self.w.stock, change=-2, reason="Damaged in transit", user=None)
        self.assertEqual((stock.allocated, stock.available), (18, 18))

    def test_database_rejects_negative_available_stock(self):
        # The CHECK constraint protects the data even if application code had a bug.
        with self.assertRaises(IntegrityError), transaction.atomic():
            RetailStock.objects.filter(pk=self.w.stock.pk).update(available=-1)

    def test_sku_is_unique_per_manufacturer_only(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProductModel.objects.create(manufacturer=self.w.nova, name="Copy", model_name="X", sku="NOV-FAN-01",
                                        coverage_terms="-")
        # A different manufacturer may use the same SKU text.
        ProductModel.objects.create(manufacturer=self.w.crescent, name="Other fan", model_name="Y", sku="NOV-FAN-01",
                                    coverage_terms="-")


class CatalogViewTests(TestCase):
    def setUp(self):
        self.w = make_world()

    def test_manufacturer_creates_product_via_form(self):
        self.client.login(email="owner@nova.test", password=PASSWORD)
        response = self.client.post(reverse("catalog:product_create"), {
            "name": "Nova Table Fan", "model_name": "NTF-12", "sku": "nov-tf-12", "category": self.w.category.pk,
            "warranty_months": 6, "coverage_terms": "Motor only", "description": "", "barcode": "", "is_active": "on",
            "trade_price": "4000", "retail_price": "5200",
        })
        self.assertEqual(response.status_code, 302)
        product = ProductModel.objects.get(manufacturer=self.w.nova, sku="NOV-TF-12")
        self.assertEqual((product.trade_price, product.retailer_margin), (Decimal("4000"), Decimal("1200")))

    def test_other_manufacturer_cannot_open_product(self):
        self.client.login(email="owner@crescent.test", password=PASSWORD)
        self.assertEqual(self.client.get(reverse("catalog:product_detail", args=[self.w.fan.pk])).status_code, 404)

    def test_sku_lookup_api_returns_stock_for_approved_partner_only(self):
        self.client.login(email="owner@city.test", password=PASSWORD)
        data = self.client.get(reverse("sales:lookup"), {"q": "nov-fan-01"}).json()
        self.assertEqual(data["exact"], self.w.fan.pk)
        self.assertEqual(data["results"][0]["available"], 20)
        self.assertEqual(data["results"][0]["retail_price"], "18500.00")
        by_name = self.client.get(reverse("sales:lookup"), {"q": "pedestal"}).json()
        self.assertEqual([r["id"] for r in by_name["results"]], [self.w.fan.pk])
        # a manufacturer the shop is not approved with shows nothing
        other = self.client.get(reverse("sales:lookup"), {"manufacturer": self.w.crescent.pk, "q": "NOV-FAN-01"}).json()
        self.assertEqual(other["results"], [])
        # once the partnership is revoked the product disappears from the POS list
        self.w.partnership.mark(Partnership.Status.REVOKED, "ended")
        self.assertEqual(self.client.get(reverse("sales:lookup")).json()["results"], [])

"""
Tests for the most important workflow: registering a sale (PRD FR-03).

Covers stock decrement, the 12-digit unit ID, warranty activation rules,
duplicate-submission protection, partnership checks, CNIC privacy,
data isolation between retailers, generated documents and a real
concurrency test for the last unit in stock.

Run with:  python manage.py test sales
"""

import re
import threading
from unittest import mock

from django.db import connection
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from accounts.models import Partnership
from catalog.models import RetailStock
from catalog.services import allocate_stock
from core.testing import CNIC, PASSWORD, make_world, sell
from deliveries.models import Delivery
from sales import services
from sales.models import Customer, Sale
from warranties.models import Warranty


class RegisterSaleTests(TestCase):
    def setUp(self):
        self.w = make_world(stock=20)

    def test_pickup_sale_decrements_stock_and_activates_warranty(self):
        sale, created = sell(self.w)
        self.assertTrue(created)
        self.assertRegex(sale.unit_id, r"^[1-9]\d{11}$")
        stock = RetailStock.objects.get(pk=self.w.stock.pk)
        self.assertEqual((stock.allocated, stock.sold, stock.available), (20, 1, 19))
        self.assertEqual(sale.warranty.status, Warranty.Status.ACTIVE)
        self.assertEqual(sale.warranty.duration_months, 12)
        self.assertFalse(Delivery.objects.filter(sale=sale).exists())

    def test_delivery_sale_keeps_warranty_pending_and_creates_delivery(self):
        sale, _ = sell(self.w, fulfilment="delivery")
        self.assertEqual(sale.warranty.status, Warranty.Status.PENDING)
        self.assertEqual(sale.deliveries.get().status, Delivery.Status.PENDING)

    def test_same_form_submitted_twice_creates_one_sale(self):
        first, created1 = sell(self.w, key="same-key")
        second, created2 = sell(self.w, key="same-key")
        self.assertEqual(first.pk, second.pk)
        self.assertEqual((created1, created2), (True, False))
        self.assertEqual(RetailStock.objects.get(pk=self.w.stock.pk).available, 19)

    def test_out_of_stock_is_blocked(self):
        RetailStock.objects.filter(pk=self.w.stock.pk).update(available=0, sold=20)
        with self.assertRaisesMessage(services.SaleError, "out of stock"):
            sell(self.w, key="x")
        self.assertEqual(Sale.objects.count(), 0)

    def test_unapproved_or_revoked_retailer_cannot_sell(self):
        with self.assertRaises(services.SaleError):
            sell(self.w, key="o1", retailer=self.w.other)
        self.w.partnership.mark(Partnership.Status.REVOKED, "ended")
        with self.assertRaises(services.SaleError):
            sell(self.w, key="o2")

    def test_unit_id_collision_is_retried(self):
        sale, _ = sell(self.w, key="a")
        with mock.patch.object(services, "generate_unit_id", side_effect=[sale.unit_id, "555555555555"]):
            second, _ = sell(self.w, key="b")
        self.assertEqual(second.unit_id, "555555555555")
        self.assertEqual(RetailStock.objects.get(pk=self.w.stock.pk).available, 18)

    def test_cnic_is_never_stored_in_plain_text(self):
        sell(self.w)
        customer = Customer.objects.get()
        self.assertEqual(customer.cnic_last4, "5671")
        digits = re.sub(r"\D", "", CNIC)
        for value in Customer.objects.values_list(flat=False).get():
            self.assertNotIn(digits, str(value))

    def test_returning_customer_is_reused(self):
        sell(self.w, key="1")
        sell(self.w, key="2")
        self.assertEqual(Customer.objects.count(), 1)


class POSViewTests(TestCase):
    def setUp(self):
        self.w = make_world(stock=20)
        self.client.login(email="owner@city.test", password=PASSWORD)

    def post_sale(self, **extra):
        data = {"manufacturer": self.w.nova.pk, "product": self.w.fan.pk, "full_name": "Ahmed Khan",
                "mobile": "0300 1112233", "email": "", "cnic": "3520212345671", "consent": "on",
                "selling_price": "18500", "payment_method": "cash", "fulfilment": "pickup",
                "idempotency_key": "pos-key-1"}
        data.update(extra)
        return self.client.post(reverse("sales:pos"), data)

    def test_pos_registers_sale_and_shows_success_page(self):
        response = self.post_sale()
        sale = Sale.objects.get()
        self.assertRedirects(response, reverse("sales:success", args=[sale.pk]))
        page = self.client.get(reverse("sales:success", args=[sale.pk]))
        self.assertContains(page, sale.unit_id[:3])

    def test_pos_requires_consent_and_valid_cnic(self):
        response = self.post_sale(consent="", cnic="123")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Sale.objects.count(), 0)

    def test_bank_transfer_needs_reference(self):
        response = self.post_sale(payment_method="bank_transfer", payment_reference="")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Sale.objects.count(), 0)

    def test_documents_are_generated(self):
        self.post_sale()
        sale = Sale.objects.get()
        for kind in ("card", "sticker"):
            png = self.client.get(reverse("sales:document", args=[sale.pk, kind, "png"]))
            self.assertEqual(png["Content-Type"], "image/png")
            self.assertTrue(png.content.startswith(b"\x89PNG"))
            pdf = self.client.get(reverse("sales:document", args=[sale.pk, kind, "pdf"]))
            self.assertTrue(pdf.content.startswith(b"%PDF"))

    def test_other_retailer_cannot_see_the_sale(self):
        self.post_sale()
        sale = Sale.objects.get()
        self.client.login(email="owner@othermart.test", password=PASSWORD)
        self.assertEqual(self.client.get(reverse("sales:detail", args=[sale.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("sales:document", args=[sale.pk, "card", "pdf"])).status_code, 404)


class LastUnitConcurrencyTests(TransactionTestCase):
    """
    Two sales of the LAST unit at the same moment, in two real database
    connections. SELECT ... FOR UPDATE must let exactly one of them win.
    (TransactionTestCase is needed because each thread commits for real.)
    """

    def test_only_one_of_two_simultaneous_sales_succeeds(self):
        w = make_world(stock=0)
        allocate_stock(manufacturer=w.nova, retailer=w.city, product=w.fan, quantity=1, user=None)
        barrier = threading.Barrier(2)
        results = []

        def worker(key):
            try:
                barrier.wait()
                sell(w, key=key, cnic="35202-765432" + key[-1] + "-1")
                results.append("ok")
            except services.SaleError:
                results.append("out")
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(f"t{i}",)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), ["ok", "out"])
        stock = RetailStock.objects.get(retailer=w.city, product=w.fan)
        self.assertEqual((stock.sold, stock.available), (1, 0))
        self.assertEqual(Sale.objects.count(), 1)

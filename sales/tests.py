"""
Tests for the most important workflow: registering a sale (PRD FR-03).

Covers stock decrement, the 12-digit unit ID, warranty activation rules,
duplicate-submission protection, partnership checks, CNIC privacy,
data isolation between retailers, generated documents and a real
concurrency test for the last unit in stock.

Run with:  python manage.py test sales
"""

import json
import re
import threading
from decimal import Decimal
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
from sales.models import Customer, Order, Sale
from warranties.models import Warranty


CUSTOMER = {"full_name": "Ahmed Khan", "mobile": "+923001112233", "email": "", "cnic": CNIC}
ORDER_DATA = {"payment_method": "cash", "fulfilment": "pickup", "delivery_address": "", "map_link": ""}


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
        self.assertFalse(Delivery.objects.filter(order=sale.order).exists())

    def test_delivery_sale_keeps_warranty_pending_and_creates_delivery(self):
        sale, _ = sell(self.w, fulfilment="delivery")
        self.assertEqual(sale.warranty.status, Warranty.Status.PENDING)
        self.assertEqual(sale.order.deliveries.get().status, Delivery.Status.PENDING)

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

    def test_sale_snapshots_cost_and_profit(self):
        sale, _ = sell(self.w)
        self.assertEqual(sale.unit_cost, Decimal("15000"))
        self.assertEqual(sale.profit, Decimal("3500"))
        self.w.fan.trade_price = Decimal("16000")
        self.w.fan.save()
        sale.refresh_from_db()
        self.assertEqual(sale.unit_cost, Decimal("15000"))  # later price changes do not rewrite history

    def test_multi_unit_order_creates_a_unit_and_warranty_each(self):
        order, created = services.register_order(
            retailer=self.w.city, user=self.w.city.owner,
            items=[{"product": self.w.fan, "qty": 3, "price": Decimal("18000")}],
            customer_data=CUSTOMER, order_data=ORDER_DATA, idempotency_key="multi")
        self.assertTrue(created)
        units = list(order.sales.all())
        self.assertEqual(len(units), 3)
        self.assertEqual(len({u.unit_id for u in units}), 3)
        self.assertTrue(all(u.warranty.status == Warranty.Status.ACTIVE for u in units))
        self.assertEqual((order.total_amount, order.total_cost, order.profit),
                         (Decimal("54000"), Decimal("45000"), Decimal("9000")))
        self.assertEqual(RetailStock.objects.get(pk=self.w.stock.pk).available, 17)
        [line] = order.lines()
        self.assertEqual(line["qty"], 3)

    def test_order_larger_than_stock_is_blocked(self):
        with self.assertRaisesMessage(services.SaleError, "Not enough stock"):
            services.register_order(
                retailer=self.w.city, user=self.w.city.owner,
                items=[{"product": self.w.fan, "qty": 21, "price": Decimal("18000")}],
                customer_data=CUSTOMER, order_data=ORDER_DATA, idempotency_key="big")
        self.assertEqual(Sale.objects.count(), 0)
        self.assertEqual(RetailStock.objects.get(pk=self.w.stock.pk).available, 20)

    def test_fill_missing_costs_updates_old_sales_only(self):
        from django.core.management import call_command
        old, _ = sell(self.w, key="old")
        Sale.objects.filter(pk=old.pk).update(unit_cost=0)
        Order.objects.filter(pk=old.order_id).update(total_cost=0)
        call_command("fill_missing_costs", "--yes", stdout=open("/dev/null", "w"))
        old.refresh_from_db()
        self.assertEqual(old.unit_cost, Decimal("15000"))
        self.assertEqual(Order.objects.get(pk=old.order_id).total_cost, Decimal("15000"))

    def test_returning_customer_is_reused(self):
        sell(self.w, key="1")
        sell(self.w, key="2")
        self.assertEqual(Customer.objects.count(), 1)


class POSViewTests(TestCase):
    def setUp(self):
        self.w = make_world(stock=20)
        self.client.login(email="owner@city.test", password=PASSWORD)

    def post_sale(self, **extra):
        items = extra.pop("items", [{"product": self.w.fan.pk, "qty": 1, "price": "18500"}])
        data = {"items": json.dumps(items), "full_name": "Ahmed Khan",
                "mobile": "0300 1112233", "email": "", "cnic": "3520212345671", "consent": "on",
                "payment_method": "cash", "fulfilment": "pickup",
                "idempotency_key": "pos-key-1"}
        data.update(extra)
        return self.client.post(reverse("sales:pos"), data)

    def test_pos_registers_sale_and_shows_the_bill(self):
        response = self.post_sale()
        sale = Sale.objects.get()
        self.assertRedirects(response, reverse("sales:order", args=[sale.order_id]))
        page = self.client.get(reverse("sales:order", args=[sale.order_id]))
        self.assertContains(page, sale.unit_id[:3])
        self.assertContains(page, sale.order.reference)

    def test_pos_cart_with_two_units_makes_one_bill_and_two_warranties(self):
        self.post_sale(items=[{"product": self.w.fan.pk, "qty": 2, "price": "18000"}])
        order = Order.objects.get()
        self.assertEqual(order.sales.count(), 2)
        self.assertEqual(Warranty.objects.filter(sale__order=order).count(), 2)
        self.assertEqual(order.total_amount, Decimal("36000"))
        self.assertEqual(order.profit, Decimal("6000"))
        bill = self.client.get(reverse("sales:order_bill", args=[order.pk]))
        self.assertContains(bill, order.reference)
        self.assertNotContains(bill, "15,000")  # the customer bill never shows the shop's cost
        pdf = self.client.get(reverse("sales:order_document", args=[order.pk, "cards"]))
        self.assertTrue(pdf.content.startswith(b"%PDF"))

    def test_pos_rejects_empty_cart_and_product_not_in_stock_list(self):
        self.assertEqual(self.post_sale(items=[]).status_code, 200)
        self.assertEqual(self.post_sale(items=[{"product": 999999, "qty": 1, "price": "1"}]).status_code, 200)
        self.assertEqual(Sale.objects.count(), 0)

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


class ProfitPagesTests(TestCase):
    """Bills & profit and Reports pages for the shop; the manufacturer sees sales value, not the shop's profit."""

    def setUp(self):
        self.w = make_world(stock=20)
        sell(self.w)

    def test_retailer_sees_profit_on_bills_and_reports(self):
        self.client.login(email="owner@city.test", password=PASSWORD)
        bills = self.client.get(reverse("sales:order_list"))
        self.assertContains(bills, "3,500")
        reports = self.client.get(reverse("dashboard:reports"))
        self.assertEqual(reports.status_code, 200)
        self.assertContains(reports, "3,500")
        home = self.client.get(reverse("dashboard:home"))
        # profit is in the page but wrapped so it stays hidden until "Show amounts" is pressed
        self.assertContains(home, 'class="secret"')
        # the POS product list (seen by the customer) never carries the shop's cost
        self.assertNotIn("trade_price", self.client.get(reverse("sales:lookup")).json()["results"][0])

    def test_manufacturer_reports_still_work_and_bills_are_shop_only(self):
        self.client.login(email="owner@nova.test", password=PASSWORD)
        self.assertEqual(self.client.get(reverse("dashboard:reports")).status_code, 200)
        order = Order.objects.get()
        self.assertIn(self.client.get(reverse("sales:order", args=[order.pk])).status_code, (403, 404))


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

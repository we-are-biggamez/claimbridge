"""
Tests for home delivery and the customer's handover OTP (PRD FR-04/05/07).

The OTP generator is patched with mock so the test knows the code that was
"sent"; in production the code only exists in the customer's SMS.

Run with:  python manage.py test deliveries
"""

from datetime import timedelta
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.testing import make_world, sell
from deliveries import services
from deliveries.models import Delivery, DeliveryContact, OTPChallenge
from warranties.models import Warranty

TOKEN = "test-link-token-abcdefghijklmnopqrstuvwxyz012345"


class DeliveryHandoverTests(TestCase):
    def setUp(self):
        self.w = make_world()
        self.sale, _ = sell(self.w, fulfilment="delivery")
        self.delivery = self.sale.order.deliveries.get()
        self.contact = DeliveryContact.objects.create(retailer=self.w.city, name="Bilal", mobile="+923009871234")
        with mock.patch.object(services, "new_url_token", return_value=TOKEN):
            self.assertTrue(services.dispatch(self.delivery, self.contact).ok)
        self.url = reverse("delivery_agent", args=[TOKEN])

    def send_code(self, code="123456"):
        with mock.patch("deliveries.otp.generate_code", return_value=code):
            return self.client.post(self.url, {"action": "send", "channel": "sms"})

    def enter(self, code):
        return self.client.post(self.url, {"action": "verify", "code": code}, follow=True)

    def test_dispatch_assigns_and_link_page_hides_cnic(self):
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.status, Delivery.Status.ASSIGNED)
        page = self.client.get(self.url)
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "35202")

    def test_correct_code_marks_delivered_and_activates_warranty(self):
        self.send_code()
        response = self.enter("123456")
        self.assertContains(response, "Delivery confirmed")
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.status, Delivery.Status.DELIVERED)
        warranty = Warranty.objects.get(sale=self.sale)
        self.assertEqual(warranty.status, Warranty.Status.ACTIVE)
        self.assertEqual(warranty.start_date, timezone.localdate())

    def test_wrong_code_does_not_deliver(self):
        self.send_code()
        response = self.enter("000000")
        self.assertContains(response, "Incorrect code")
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.status, Delivery.Status.ASSIGNED)
        self.assertEqual(Warranty.objects.get(sale=self.sale).status, Warranty.Status.PENDING)

    def test_code_locks_after_five_wrong_attempts(self):
        self.send_code()
        for _ in range(5):
            self.enter("000000")
        self.enter("123456")  # the right code no longer works
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.status, Delivery.Status.ASSIGNED)

    def test_expired_code_is_rejected(self):
        self.send_code()
        OTPChallenge.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.enter("123456")
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.status, Delivery.Status.ASSIGNED)

    def test_code_cannot_be_reused_and_link_becomes_read_only(self):
        self.send_code()
        self.enter("123456")
        response = self.client.post(self.url, {"action": "verify", "code": "123456"})
        self.assertContains(response, "Delivery confirmed")      # just the confirmation page
        self.assertEqual(Delivery.objects.filter(status=Delivery.Status.DELIVERED).count(), 1)

    def test_redispatch_invalidates_old_link_and_codes(self):
        self.send_code()
        with mock.patch.object(services, "new_url_token", return_value=TOKEN + "x"):
            services.dispatch(self.delivery, self.contact)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertFalse(OTPChallenge.objects.filter(invalidated_at__isnull=True, consumed_at__isnull=True).exists())

    def test_cancelled_delivery_link_stops_working_and_stock_is_not_restored(self):
        services.cancel(self.delivery, "Customer not home")
        self.assertEqual(self.client.get(self.url).status_code, 410)
        self.w.stock.refresh_from_db()
        self.assertEqual(self.w.stock.available, 19)
        new = services.create_new_delivery(self.sale.order)
        self.assertEqual(new.status, Delivery.Status.PENDING)

    def test_expired_link_is_rejected(self):
        Delivery.objects.filter(pk=self.delivery.pk).update(link_expires_at=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.client.get(self.url).status_code, 410)

    def test_contact_of_another_retailer_cannot_be_assigned(self):
        foreign = DeliveryContact.objects.create(retailer=self.w.other, name="X", mobile="+923001231234")
        with self.assertRaises(services.DeliveryError):
            services.dispatch(self.delivery, foreign)


class MultiUnitDeliveryTests(TestCase):
    """One bill with two units goes out as ONE delivery; the OTP activates both warranties."""

    def test_handover_activates_every_warranty_on_the_bill(self):
        from decimal import Decimal

        from sales.services import register_order
        w = make_world()
        order, _ = register_order(
            retailer=w.city, user=w.city.owner,
            items=[{"product": w.fan, "qty": 2, "price": Decimal("18500")}],
            customer_data={"full_name": "Ahmed Khan", "mobile": "+923001112233", "email": "", "cnic": "35202-1234567-1"},
            order_data={"payment_method": "cash", "fulfilment": "delivery",
                        "delivery_address": "House 1, Street 2, Lahore", "map_link": ""},
            idempotency_key="two-fans")
        delivery = order.deliveries.get()
        self.assertEqual(Delivery.objects.count(), 1)
        self.assertIn("x2", delivery.summary)
        contact = DeliveryContact.objects.create(retailer=w.city, name="Bilal", mobile="+923009871234")
        with mock.patch.object(services, "new_url_token", return_value=TOKEN):
            services.dispatch(delivery, contact)
        url = reverse("delivery_agent", args=[TOKEN])
        with mock.patch("deliveries.otp.generate_code", return_value="123456"):
            self.client.post(url, {"action": "send", "channel": "sms"})
        self.client.post(url, {"action": "verify", "code": "123456"})
        statuses = {w.status for w in Warranty.objects.filter(sale__order=order)}
        self.assertEqual(statuses, {Warranty.Status.ACTIVE})
